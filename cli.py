"""CLI for ingesting NCERT Mathematics PDFs and querying the RAG pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.chunker import build_chunks
from src.config import get_settings
from src.indexer import build_hybrid_index
from src.ingest import ingest_pdfs
from src.ocr_vision import OpenRouterVisionDescriber
from src.rag import MathsRAGPipeline
from src.subject_store import SubjectStore, UPLOADABLE_SUBJECTS


def run_ingest(
    classes: list[int] | None = None,
    include_prelims: bool = False,
    enable_ocr: bool = True,
    enable_vision: bool = False,
) -> dict:
    settings = get_settings()
    vision = (
        OpenRouterVisionDescriber(
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            model=settings.vision_model,
        )
        if enable_vision
        else None
    )
    print(f"Scanning NCERT PDFs in: {settings.ncert_data_dir} (ocr={enable_ocr}, vision={enable_vision})")
    pages, manifest = ingest_pdfs(
        data_dir=settings.ncert_data_dir,
        output_dir=settings.processed_dir,
        classes=classes,
        include_prelims=include_prelims,
        enable_ocr=enable_ocr,
        enable_vision=enable_vision,
        vision_provider=vision,
    )
    print(f"Extracted {len(pages)} pages across {manifest['total_pdfs']} PDFs.")

    chunks = build_chunks(pages, output_dir=settings.processed_dir)
    print(f"Created {len(chunks)} math-aware chunks. Building hybrid FAISS + BM25 index...")

    info = build_hybrid_index(
        chunks=chunks,
        index_dir=settings.index_dir,
        embedding_model_name=settings.embedding_model,
    )
    print(f"Index built successfully in {settings.index_dir}: {json.dumps(info)}")
    return {"manifest": manifest, "index_info": info}


def main() -> None:
    parser = argparse.ArgumentParser(description="NCERT Maths (Classes 1-12) RAG CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Parse PDFs and build FAISS + BM25 index")
    p_ingest.add_argument(
        "--classes",
        type=int,
        nargs="*",
        help="Optional specific class numbers (1-12) to ingest",
    )
    p_ingest.add_argument(
        "--include-prelims",
        action="store_true",
        help="Also index prelim/foreword PDFs (*ps.pdf)",
    )
    p_ingest.add_argument("--no-ocr", action="store_true", help="Disable RapidOCR on scanned pages")
    p_ingest.add_argument("--with-vision", action="store_true", help="Caption diagram pages via OpenRouter Vision")

    p_subj = sub.add_parser("ingest-subject", help="Bulk-ingest PDFs/notes into Science/Physics/Chem/Bio/PYQs/Notes")
    p_subj.add_argument("--subject", required=True, choices=list(UPLOADABLE_SUBJECTS))
    p_subj.add_argument("--dir", required=True, help="Local folder containing PDF/TXT/MD study materials")
    p_subj.add_argument("--default-class", type=int, default=10, help="Fallback class (1-12) if folder names omit class")

    p_ask = sub.add_parser("ask", help="Ask a mathematics question")
    p_ask.add_argument("question", type=str, help="Question to ask")
    p_ask.add_argument("--class", dest="class_num", type=int, default=None, help="Class 1-12")
    p_ask.add_argument("--mode", choices=["exact", "upto"], default="exact")
    p_ask.add_argument("--top-k", type=int, default=6)
    p_ask.add_argument("--model", type=str, default=None)

    sub.add_parser("stats", help="Show current index statistics")

    args = parser.parse_args()
    settings = get_settings()

    if args.command == "ingest":
        run_ingest(
            classes=args.classes,
            include_prelims=args.include_prelims,
            enable_ocr=not args.no_ocr,
            enable_vision=args.with_vision,
        )
    elif args.command == "ingest-subject":
        store = SubjectStore(settings)
        res = store.ingest_folder(args.subject, Path(args.dir), default_class=args.default_class)
        print(f"Indexed {res['uploaded_files']} file(s) -> {res['total_chunks']} chunks in '{res['subject']}'.")
    elif args.command == "ask":
        rag = MathsRAGPipeline(settings)
        res = rag.ask(
            question=args.question,
            class_num=args.class_num,
            class_mode=args.mode,
            top_k=args.top_k,
            model=args.model,
        )
        print("\n=== Answer ===")
        print(res.answer)
        print("\n=== Sources ===")
        for src in res.sources:
            print(
                f"- Class {src['class_num']} | {src['chapter_title']} | "
                f"Page {src['page_num']} ({src['file_name']}) [score={src['score']}]"
            )
    elif args.command == "stats":
        info_file = Path(settings.index_dir) / "index_info.json"
        manifest_file = Path(settings.processed_dir) / "manifest.json"
        if not info_file.exists():
            print("Index not built yet. Run: python cli.py ingest")
            return
        print("Index info:", info_file.read_text(encoding="utf-8"))
        if manifest_file.exists():
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            print(f"PDFs: {manifest['total_pdfs']}, Pages: {manifest['total_pages']}")


if __name__ == "__main__":
    main()
