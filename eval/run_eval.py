"""Automated retrieval & groundedness evaluation benchmark for NCERT Mathematics RAG."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.rag import MathsRAGPipeline
from src.retriever import HybridRetriever


def evaluate_retrieval(
    retriever: HybridRetriever,
    cases: list[dict],
    top_k: int = 6,
) -> dict:
    """Measure Hit@K (class+chapter), Keyword Hit@K, MRR@K, and retrieval latency."""
    # Warm up embedder + reranker before timing
    if cases:
        retriever.retrieve(cases[0]["query"], top_k=top_k, class_num=cases[0].get("class_filter"))

    details: list[dict] = []
    latencies_ms: list[float] = []
    chapter_hits = 0
    keyword_hits = 0
    reciprocal_ranks: list[float] = []

    for case in cases:
        t0 = time.perf_counter()
        hits = retriever.retrieve(
            case["query"],
            top_k=top_k,
            class_num=case.get("class_filter"),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        exp_cls = case["expected_class"]
        exp_ch = case["expected_chapter"]
        kws = [k.lower() for k in case.get("keywords", [])]

        rr = 0.0
        matched_ch = False
        for rank, h in enumerate(hits, start=1):
            if h.class_num == exp_cls and h.chapter_num == exp_ch:
                matched_ch = True
                rr = 1.0 / rank
                break

        combined_text = " ".join((h.chapter_title + " " + h.text).lower() for h in hits)
        matched_kw = any(kw in combined_text for kw in kws) if kws else True

        if matched_ch:
            chapter_hits += 1
        if matched_kw:
            keyword_hits += 1
        reciprocal_ranks.append(rr)

        details.append(
            {
                "id": case["id"],
                "query": case["query"],
                "chapter_hit": matched_ch,
                "keyword_hit": matched_kw,
                "rr": round(rr, 4),
                "latency_ms": round(elapsed_ms, 1),
                "top1": (
                    f"C{hits[0].class_num} {hits[0].chapter_title} p.{hits[0].page_num}"
                    if hits
                    else "NONE"
                ),
            }
        )

    n = len(cases) or 1
    sorted_lat = sorted(latencies_ms)
    p95 = sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95))] if sorted_lat else 0.0

    return {
        "total_cases": len(cases),
        "top_k": top_k,
        "chapter_hit_rate": round(chapter_hits / n, 4),
        "keyword_hit_rate": round(keyword_hits / n, 4),
        "mrr": round(sum(reciprocal_ranks) / n, 4),
        "mean_latency_ms": round(statistics.mean(latencies_ms), 1) if latencies_ms else 0.0,
        "p95_latency_ms": round(p95, 1),
        "misses": [d for d in details if not d["chapter_hit"]],
        "details": details,
    }


def evaluate_llm_sample(rag: MathsRAGPipeline, cases: list[dict], limit: int = 3) -> list[dict]:
    """Run a small live OpenRouter sample to verify answer length and textbook citation formatting."""
    results: list[dict] = []
    for case in cases[:limit]:
        res = rag.ask(case["query"], class_num=case.get("class_filter"), use_cache=False)
        has_citation = f"Class {case['expected_class']}" in res.answer or "Class " in res.answer
        results.append(
            {
                "id": case["id"],
                "model_used": res.model_used,
                "answer_len": len(res.answer),
                "has_citation": has_citation,
                "passed": len(res.answer) >= 120 and has_citation,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NCERT Maths RAG retrieval evaluation")
    parser.add_argument("--dataset", type=Path, default=PROJECT_ROOT / "eval" / "golden_questions.json")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--no-reranker", action="store_true", help="Disable CrossEncoder reranker for A/B comparison")
    parser.add_argument("--check-llm", action="store_true", help="Also run 3 live OpenRouter groundedness checks")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "eval" / "latest_report.json")
    args = parser.parse_args()

    settings = get_settings()
    cases = json.loads(args.dataset.read_text(encoding="utf-8"))
    retriever = HybridRetriever(
        index_dir=settings.index_dir,
        embedding_model_name=settings.embedding_model,
        enable_reranker=(settings.enable_reranker and not args.no_reranker),
        reranker_model_name=settings.reranker_model,
    )

    report = evaluate_retrieval(retriever, cases, top_k=args.top_k)
    report["reranker_enabled"] = bool(retriever.reranker is not None)

    if args.check_llm:
        rag = MathsRAGPipeline(settings=settings, retriever=retriever)
        report["llm_sample"] = evaluate_llm_sample(rag, cases, limit=3)

    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"Eval Complete ({report['total_cases']} cases, reranker={report['reranker_enabled']}):\n"
        f"  Chapter Hit@{args.top_k}: {report['chapter_hit_rate']*100:.1f}%\n"
        f"  Keyword Hit@{args.top_k}: {report['keyword_hit_rate']*100:.1f}%\n"
        f"  MRR@{args.top_k}:         {report['mrr']:.4f}\n"
        f"  Latency:       mean={report['mean_latency_ms']} ms | p95={report['p95_latency_ms']} ms"
    )
    if report["misses"]:
        print("  Misses:")
        for m in report["misses"]:
            print(f"    - {m['id']}: {m['query']} -> got {m['top1']}")


if __name__ == "__main__":
    main()
