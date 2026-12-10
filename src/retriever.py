"""Hybrid FAISS + BM25 retriever with query parsing, reranking, and adjacent-page stitching."""

from __future__ import annotations

import json
import pickle
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import faiss
import numpy as np

from src.indexer import SentenceTransformerEmbedder, TextEmbedder, tokenize_for_bm25
from src.ingest import normalize_math_glyphs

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


def clean_chapter_title(title: str) -> str:
    """Strip trailing printed page numbers and normalize ALL-CAPS NCERT titles."""
    cleaned = re.sub(r"\s+\d{1,4}$", "", (title or "").strip()).strip()
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        rest = rest.strip()
        if rest.isupper():
            rest = rest.title()
        return f"{prefix.strip()}: {rest}"
    return cleaned.title() if cleaned.isupper() else cleaned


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
    """Loads persisted FAISS + BM25 indexes and performs grade-filtered hybrid search."""

    def __init__(
        self,
        index_dir: Path,
        embedding_model_name: str = "BAAI/bge-small-en-v1.5",
        embedder: TextEmbedder | None = None,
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

        # Build fast (file_name, page_num) lookup for adjacent-page stitching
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

        # Dense search (cosine similarity since embeddings are L2-normalized)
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

        # Sparse BM25 search with stopwords removed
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

        # Multi-signal reranking: RRF + dense similarity + topic token & bigram coverage + exact ref + class hint
        ref_matches = [m.lower() for m in EXACT_REF_RE.findall(query)]
        mentioned_classes = {int(m) for m in CLASS_MENTION_RE.findall(query) if 1 <= int(m) <= 12}
        wants_appendix = any(w in query.lower() for w in ("appendix", "modelling", "proofs in mathematics"))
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

            clean_title = clean_chapter_title(meta["chapter_title"])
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

        results: list[RetrievedChunk] = []
        seen_signatures: set[str] = set()

        for idx, score, topic_hits in scored:
            if len(results) >= top_k:
                break

            if len(results) >= 2:
                if max_topic_hits > 0 and topic_hits == 0 and score < top_score * 0.78:
                    continue
                if score < top_score * 0.52:
                    continue

            meta = self.chunks_meta[idx]
            sig = re.sub(r"\s+", " ", meta["text"][:140].strip().lower())
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)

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
                    chapter_title=clean_chapter_title(meta["chapter_title"]),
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
