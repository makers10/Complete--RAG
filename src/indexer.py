"""Hybrid FAISS + BM25 index builder for NCERT Mathematics chunks."""

from __future__ import annotations

import json
import pickle
import re
from dataclasses import asdict
from pathlib import Path
from typing import Protocol, Sequence

import faiss
import numpy as np
from rank_bm25 import BM25Okapi

from src.chunker import ChunkRecord

TOKEN_RE = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?|[+\-*/=^<>]")


class TextEmbedder(Protocol):
    def encode(self, texts: Sequence[str], batch_size: int = 64) -> np.ndarray:
        ...


class SentenceTransformerEmbedder:
    """Wrapper around sentence-transformers producing L2-normalized float32 embeddings."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model = SentenceTransformer(model_name)

    def encode(self, texts: Sequence[str], batch_size: int = 64) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        vectors = self.model.encode(
            list(texts),
            batch_size=batch_size,
            show_progress_bar=False,
            normalize_embeddings=True,
        )
        arr = np.asarray(vectors, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return arr


def tokenize_for_bm25(text: str) -> list[str]:
    """Tokenize math and prose preserving decimals like 8.1 and operators."""
    return TOKEN_RE.findall(text.lower())


def build_hybrid_index(
    chunks: list[ChunkRecord],
    index_dir: Path,
    embedding_model_name: str = "BAAI/bge-small-en-v1.5",
    embedder: TextEmbedder | None = None,
    batch_size: int = 64,
) -> dict:
    """Build and persist FAISS (cosine/IP) + BM25 indexes along with chunk metadata."""
    if not chunks:
        raise ValueError("Cannot build index from empty chunk list.")

    index_dir.mkdir(parents=True, exist_ok=True)
    active_embedder = embedder or SentenceTransformerEmbedder(embedding_model_name)

    texts = [c.search_text for c in chunks]
    embeddings = active_embedder.encode(texts, batch_size=batch_size)
    if embeddings.dtype != np.float32:
        embeddings = embeddings.astype(np.float32)
    faiss.normalize_L2(embeddings)

    dim = int(embeddings.shape[1])
    faiss_index = faiss.IndexFlatIP(dim)
    faiss_index.add(embeddings)
    faiss.write_index(faiss_index, str(index_dir / "faiss.index"))

    tokenized_corpus = [tokenize_for_bm25(t) for t in texts]
    bm25 = BM25Okapi(tokenized_corpus)
    with (index_dir / "bm25.pkl").open("wb") as f:
        pickle.dump(bm25, f)

    meta_list = [asdict(c) for c in chunks]
    (index_dir / "chunks_meta.json").write_text(
        json.dumps(meta_list, ensure_ascii=False),
        encoding="utf-8",
    )

    info = {
        "embedding_model": embedding_model_name,
        "dimension": dim,
        "total_chunks": len(chunks),
        "classes": sorted({c.class_num for c in chunks if c.class_num > 0}),
    }
    (index_dir / "index_info.json").write_text(
        json.dumps(info, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return info
