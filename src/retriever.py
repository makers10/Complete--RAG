"""Hybrid FAISS + BM25 retriever with cross-encoder reranking, Part-2 mapping, and adjacent-page stitching."""

from __future__ import annotations

import json
import math
import pickle
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence

import faiss
import numpy as np

from src.indexer import SentenceTransformerEmbedder, TextEmbedder, tokenize_for_bm25
from src.ingest import dedupe_faux_bold, normalize_math_glyphs

EXACT_REF_RE = re.compile(r"\b(?:exercise|theorem|example)\s+\d+(?:\.\d+)?\b", re.IGNORECASE)
EX_SHORTHAND_RE = re.compile(r"\bex\.?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE)
THM_SHORTHAND_RE = re.compile(r"\bthm\.?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE)
CLASS_MENTION_RE = re.compile(r"\bclass\s+(\d{1,2})\b", re.IGNORECASE)

QUERY_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "do", "does",
    "for", "from", "give", "how", "i", "in", "into", "is", "it", "me", "of", "on",
    "or", "please", "show", "tell", "that", "the", "this", "to", "what", "when",
    "where", "which", "who", "why", "will", "with", "you", "your",
    "easy", "way", "simple", "explain", "describe", "help", "understand", "ncert",
}

GENERIC_MATH_WORDS = {
    "theorem", "theorems", "formula", "formulas", "statement", "proof", "prove",
    "example", "examples", "exercise", "exercises", "chapter", "class", "question",
    "questions", "problem", "problems", "answer", "answers", "define", "definition",
    "solve", "find", "difference", "between", "concept", "basics", "basic", "about",
    "maths", "mathematics", "plot", "graph", "quiz", "mcq", "mcqs", "hint", "step",
}

FOUNDATIONAL_ARITHMETIC_TERMS = {
    "add", "addition", "sum", "subtract", "subtraction", "multiply", "multiplication",
    "product", "divide", "division", "quotient", "counting", "place", "number",
}

HIGHER_MATH_CONTEXT = {
    "vector", "vectors", "matrix", "matrices", "determinant", "determinants",
    "complex", "polynomial", "polynomials", "rational", "algebraic", "expression",
    "expressions", "decimal", "decimals", "fraction", "fractions", "integer", "integers",
    "modulo", "trigonometric", "calculus", "differential", "integral",
}


class Reranker(Protocol):
    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        ...


class CrossEncoderReranker:
    """Lazy-loading SentenceTransformers CrossEncoder reranker (sigmoid probabilities)."""

    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2") -> None:
        self.model_name = model_name
        self._model = None
        self._load_failed = False

    def _ensure_loaded(self) -> bool:
        if self._model is not None:
            return True
        if self._load_failed:
            return False
        try:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name)
            return True
        except Exception:
            self._load_failed = True
            return False

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages or not self._ensure_loaded():
            return []
        pairs = [(query, p) for p in passages]
        logits = self._model.predict(pairs, show_progress_bar=False)
        return [1.0 / (1.0 + math.exp(-float(x))) for x in logits]


def clean_chapter_title(
    title: str,
    class_num: int | None = None,
    part: int = 1,
    chapter_num: int | None = None,
) -> str:
    """Strip printed page digits, faux-bold duplicates, normalize ALL-CAPS, and map Part-2 NCERT chapters."""
    cleaned = dedupe_faux_bold((title or "").strip())
    cleaned = re.sub(r"\s+\d{1,4}$", "", cleaned).strip()
    cleaned = re.sub(r"(?<=[A-Za-z])\d{1,4}$", "", cleaned).strip()

    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        rest = dedupe_faux_bold(rest.strip())
        rest = re.sub(r"^(?:Chapter)\b\s*", "", rest, flags=re.IGNORECASE).strip() or rest
        rest = re.sub(r"(?<=[A-Za-z])\d{1,4}(?=\s|$)", "", rest).strip()
        rest = re.sub(r"\b(\d{1,2})\1\b", r"\1", rest)
        if rest.isupper():
            rest = rest.title()
        cleaned = f"{prefix.strip()}: {rest}"
    elif cleaned.isupper():
        cleaned = cleaned.title()

    # Map Class 12 Part 2 (lemh201..lemh207) -> overall NCERT Chapters 7..13
    if class_num == 12 and part == 2 and chapter_num is not None:
        overall_ch = chapter_num + 6
        cleaned = re.sub(rf"^Chapter\s+{chapter_num}\b", f"Chapter {overall_ch}", cleaned)
    elif part == 2 and class_num in {7, 8, 9} and not cleaned.startswith("Part 2"):
        cleaned = f"Part 2 • {cleaned}"

    return cleaned


def normalize_math_query(query: str) -> str:
    """Expand common shorthand like `Ex 8.3` -> `Exercise 8.3` and `Thm 6.1` -> `Theorem 6.1`."""
    q = EX_SHORTHAND_RE.sub(r"Exercise \1", query)
    q = THM_SHORTHAND_RE.sub(r"Theorem \1", q)
    return q


@dataclass
class RetrievedChunk:
    chunk_id: str
    class_num: int
    book_name: str
    part: int
    doc_type: str
    chapter_num: int | None
    chapter_title: str
    page_num: int
    file_name: str
    section_type: str
    text: str
    score: float
    dense_rank: int | None
    bm25_rank: int | None


class HybridRetriever:
    """Loads persisted FAISS + BM25 indexes and performs grade-filtered hybrid search + reranking."""

    def __init__(
        self,
        index_dir: Path,
        embedding_model_name: str = "BAAI/bge-small-en-v1.5",
        embedder: TextEmbedder | None = None,
        reranker: Reranker | None = None,
        enable_reranker: bool = True,
        reranker_model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
    ) -> None:
        self.index_dir = index_dir
        info_path = index_dir / "index_info.json"
        self.index_info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
        model_name = self.index_info.get("embedding_model", embedding_model_name)

        self.faiss_index = faiss.read_index(str(index_dir / "faiss.index"))
        with (index_dir / "bm25.pkl").open("rb") as f:
            self.bm25 = pickle.load(f)
        self.chunks_meta: list[dict] = json.loads(
            (index_dir / "chunks_meta.json").read_text(encoding="utf-8")
        )
        self.embedder = embedder or SentenceTransformerEmbedder(model_name)

        self.reranker: Reranker | None = None
        if reranker is not None:
            self.reranker = reranker
        elif enable_reranker and isinstance(self.embedder, SentenceTransformerEmbedder):
            # Enable real CrossEncoder only when running with real SentenceTransformer (not synthetic unit-test embedders)
            self.reranker = CrossEncoderReranker(reranker_model_name)

        self.page_lookup: dict[tuple[str, int], list[int]] = defaultdict(list)
        for idx, meta in enumerate(self.chunks_meta):
            self.page_lookup[(meta["file_name"], int(meta["page_num"]))].append(idx)

    def _matches_filter(
        self,
        meta: dict,
        class_num: int | None,
        class_mode: str,
        include_answers: bool,
    ) -> bool:
        if not include_answers and meta.get("doc_type") == "answers":
            return False
        if class_num is not None:
            c = meta.get("class_num", 0)
            if class_mode == "upto":
                if c > class_num or c <= 0:
                    return False
            else:
                if c != class_num:
                    return False
        return True

    def _stitch_next_page(self, meta: dict, raw_text: str) -> str:
        """Append continuation from page_num+1 when a chapter chunk ends mid-thought or with ':'."""
        if meta.get("doc_type") != "chapter":
            return raw_text
        stripped = raw_text.rstrip()
        if not stripped:
            return raw_text
        ends_unfinished = stripped.endswith(":") or stripped[-1] not in ".?!)]"
        if not ends_unfinished:
            return raw_text

        next_indices = self.page_lookup.get((meta["file_name"], int(meta["page_num"]) + 1))
        if not next_indices:
            return raw_text
        next_meta = self.chunks_meta[next_indices[0]]
        continuation = next_meta["text"][:650].strip()
        if not continuation:
            return raw_text
        return f"{raw_text}\n\n[Continued on Page {int(meta['page_num']) + 1}]\n{continuation}"

    def retrieve(
        self,
        query: str,
        top_k: int = 6,
        class_num: int | None = None,
        class_mode: str = "exact",
        include_answers: bool = True,
    ) -> list[RetrievedChunk]:
        query = normalize_math_query(query.strip())
        if not query:
            return []

        n_docs = len(self.chunks_meta)
        if n_docs == 0:
            return []

        # 1. Dense search (cosine similarity since embeddings are L2-normalized)
        q_vec = self.embedder.encode([query])
        if q_vec.dtype != np.float32:
            q_vec = q_vec.astype(np.float32)
        faiss.normalize_L2(q_vec)

        candidate_k = min(n_docs, max(top_k * 15, 100))
        d_scores, indices = self.faiss_index.search(q_vec, candidate_k)

        dense_ranks: dict[int, int] = {}
        dense_sims: dict[int, float] = {}
        rank_counter = 1
        for sim, idx in zip(d_scores[0], indices[0]):
            if idx < 0 or idx >= n_docs:
                continue
            i = int(idx)
            if self._matches_filter(self.chunks_meta[i], class_num, class_mode, include_answers):
                dense_ranks[i] = rank_counter
                dense_sims[i] = float(sim)
                rank_counter += 1
                if rank_counter > max(top_k * 6, 36):
                    break

        # 2. Sparse BM25 search with stopwords removed
        raw_tokens = tokenize_for_bm25(query)
        filtered_tokens = [t for t in raw_tokens if t not in QUERY_STOPWORDS]
        topic_tokens = [t for t in filtered_tokens if t not in GENERIC_MATH_WORDS and len(t) >= 3]
        topic_bigrams = [f"{topic_tokens[i]} {topic_tokens[i + 1]}" for i in range(len(topic_tokens) - 1)]
        bm25_query_tokens = filtered_tokens or raw_tokens

        bm25_ranks: dict[int, int] = {}
        if bm25_query_tokens:
            bm25_scores = self.bm25.get_scores(bm25_query_tokens)
            sorted_idx = np.argsort(bm25_scores)[::-1]
            rank_counter = 1
            for idx in sorted_idx:
                i = int(idx)
                if bm25_scores[i] <= 0:
                    break
                if self._matches_filter(self.chunks_meta[i], class_num, class_mode, include_answers):
                    bm25_ranks[i] = rank_counter
                    rank_counter += 1
                    if rank_counter > max(top_k * 6, 36):
                        break

        # Fallback scan if dense top-k missed heavily filtered classes
        if not dense_ranks and not bm25_ranks and class_num is not None:
            all_scores, all_indices = self.faiss_index.search(q_vec, n_docs)
            rank_counter = 1
            for sim, idx in zip(all_scores[0], all_indices[0]):
                if idx < 0:
                    continue
                i = int(idx)
                if self._matches_filter(self.chunks_meta[i], class_num, class_mode, include_answers):
                    dense_ranks[i] = rank_counter
                    dense_sims[i] = float(sim)
                    rank_counter += 1
                    if rank_counter > max(top_k * 3, 18):
                        break

        # 3. Hybrid Fusion + Lexical/Reference Scoring
        ref_matches = [m.lower() for m in EXACT_REF_RE.findall(query)]
        mentioned_classes = {int(m) for m in CLASS_MENTION_RE.findall(query) if 1 <= int(m) <= 12}
        wants_appendix = any(w in query.lower() for w in ("appendix", "modelling", "proofs in mathematics"))
        is_foundational_arith = (
            class_num is None
            and not mentioned_classes
            and any(t in FOUNDATIONAL_ARITHMETIC_TERMS for t in topic_tokens)
            and not any(t in HIGHER_MATH_CONTEXT for t in raw_tokens)
        )
        rrf_k = 60.0

        scored: list[tuple[int, float, int]] = []
        all_candidates = set(dense_ranks.keys()) | set(bm25_ranks.keys())
        max_dense_sim = max(dense_sims.values(), default=0.0)

        for idx in all_candidates:
            meta = self.chunks_meta[idx]
            score = 0.0
            if idx in dense_ranks:
                score += 1.0 / (rrf_k + dense_ranks[idx])
            if idx in bm25_ranks:
                score += 1.0 / (rrf_k + bm25_ranks[idx])

            sim = dense_sims.get(idx, 0.0)
            score += 0.008 * max(0.0, sim)

            clean_title = clean_chapter_title(
                meta["chapter_title"],
                class_num=meta.get("class_num"),
                part=meta.get("part", 1),
                chapter_num=meta.get("chapter_num"),
            )
            haystack = re.sub(r"\s+", " ", (clean_title + " " + meta["text"]).lower())

            topic_hits = sum(1 for tok in topic_tokens if tok in haystack)
            if topic_tokens:
                score += 0.014 * (topic_hits / len(topic_tokens))

            if topic_bigrams:
                bigram_hits = sum(1 for bg in topic_bigrams if bg in haystack)
                score += 0.010 * (bigram_hits / len(topic_bigrams))

            if ref_matches and any(ref in haystack for ref in ref_matches):
                score += 0.020

            if class_num is None and mentioned_classes and meta["class_num"] in mentioned_classes:
                score += 0.012

            if is_foundational_arith:
                c_num = meta.get("class_num", 0)
                if 1 <= c_num <= 6:
                    score += 0.012
                elif c_num >= 11:
                    score *= 0.72

            if meta.get("doc_type") == "appendix" and not wants_appendix:
                score *= 0.72

            if topic_tokens and topic_hits == 0 and max_dense_sim > 0 and sim < max_dense_sim * 0.85:
                score *= 0.55

            scored.append((idx, score, topic_hits))

        scored.sort(key=lambda x: x[1], reverse=True)
        if not scored:
            return []

        top_score = scored[0][1]
        max_topic_hits = max(x[2] for x in scored)

        # Deduplicate & prune obvious noise before CrossEncoder reranking
        shortlist: list[tuple[int, float]] = []
        seen_signatures: set[str] = set()
        rerank_pool = max(top_k * 2, 12)

        for idx, score, topic_hits in scored:
            if len(shortlist) >= rerank_pool:
                break
            if len(shortlist) >= 2:
                if max_topic_hits > 0 and topic_hits == 0 and score < top_score * 0.78:
                    continue
                if score < top_score * 0.52:
                    continue
            meta = self.chunks_meta[idx]
            sig = re.sub(r"\s+", " ", meta["text"][:140].strip().lower())
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            shortlist.append((idx, score))

        # 4. Cross-Encoder Reranking on top candidates
        if self.reranker is not None and len(shortlist) > 1:
            passages = [
                f"{clean_chapter_title(self.chunks_meta[idx]['chapter_title'], self.chunks_meta[idx].get('class_num'), self.chunks_meta[idx].get('part', 1), self.chunks_meta[idx].get('chapter_num'))}\n"
                f"{normalize_math_glyphs(self.chunks_meta[idx]['text'][:700])}"
                for idx, _ in shortlist
            ]
            ce_probs = self.reranker.score(query, passages)
            if len(ce_probs) == len(shortlist):
                max_h = max(s for _, s in shortlist) or 1.0
                blended: list[tuple[int, float]] = []
                for (idx, h_score), ce_prob in zip(shortlist, ce_probs):
                    h_norm = h_score / max_h
                    blended.append((idx, 0.55 * h_norm + 0.45 * ce_prob))
                blended.sort(key=lambda x: x[1], reverse=True)
                shortlist = blended

        # 5. Build final top_k results with adjacent-page stitching & clean titles
        results: list[RetrievedChunk] = []
        for idx, score in shortlist[:top_k]:
            meta = self.chunks_meta[idx]
            final_text = self._stitch_next_page(meta, meta["text"]) if len(results) < 2 else meta["text"]
            final_text = normalize_math_glyphs(final_text)

            results.append(
                RetrievedChunk(
                    chunk_id=meta["chunk_id"],
                    class_num=meta["class_num"],
                    book_name=meta["book_name"],
                    part=meta["part"],
                    doc_type=meta["doc_type"],
                    chapter_num=meta["chapter_num"],
                    chapter_title=clean_chapter_title(
                        meta["chapter_title"],
                        class_num=meta.get("class_num"),
                        part=meta.get("part", 1),
                        chapter_num=meta.get("chapter_num"),
                    ),
                    page_num=meta["page_num"],
                    file_name=meta["file_name"],
                    section_type=meta["section_type"],
                    text=final_text,
                    score=round(score, 6),
                    dense_rank=dense_ranks.get(idx),
                    bm25_rank=bm25_ranks.get(idx),
                )
            )
        return results
