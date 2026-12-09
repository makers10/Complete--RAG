"""Math-aware chunking for NCERT Mathematics pages."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from src.ingest import PageRecord

SECTION_BOUNDARY_RE = re.compile(
    r"(?m)(?=^(?:EXERCISE\s+\d+(?:\.\d+)?|Example\s+\d+|Theorem\s+\d+(?:\.\d+)?|"
    r"Summary|Let\s+Us\s+Explore|Try\s+These|Think\s+and\s+Discuss)\b)"
)


@dataclass
class ChunkRecord:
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
    search_text: str


def detect_section_type(text: str, doc_type: str) -> str:
    """Classify the math chunk into a lightweight pedagogical type."""
    if doc_type in {"answers", "appendix", "supplementary"}:
        return doc_type
    low = text[:350].lower()
    if re.search(r"\bexercise\s+\d", low):
        return "exercise"
    if re.search(r"\btheorem\s+\d|\bproof\s*:", low):
        return "theorem"
    if re.search(r"\bexample\s+\d", low):
        return "example"
    if re.search(r"\bsummary\b", low):
        return "summary"
    return "concept"


def _split_long_block(block: str, chunk_size: int, overlap: int) -> list[str]:
    """Split a block along paragraph/sentence boundaries with overlap."""
    if len(block) <= chunk_size:
        return [block]

    parts: list[str] = []
    start = 0
    length = len(block)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            # Prefer paragraph break, then newline, then sentence/space
            split_at = -1
            for sep in ("\n\n", "\n", ". ", " "):
                pos = block.rfind(sep, start + int(chunk_size * 0.45), end)
                if pos != -1:
                    split_at = pos + len(sep)
                    break
            if split_at > start:
                end = split_at

        piece = block[start:end].strip()
        if piece:
            parts.append(piece)

        if end >= length:
            break
        next_start = max(start + 1, end - overlap)
        start = next_start

    return parts


def chunk_page_record(
    page: PageRecord,
    chunk_size: int = 1500,
    overlap: int = 220,
) -> list[ChunkRecord]:
    """Split a single page into math-aware overlapping chunks with rich metadata."""
    raw_segments = [seg.strip() for seg in SECTION_BOUNDARY_RE.split(page.text) if seg.strip()]
    if not raw_segments:
        raw_segments = [page.text.strip()]

    # Merge tiny segments before splitting oversized ones
    merged_segments: list[str] = []
    for seg in raw_segments:
        if merged_segments and len(merged_segments[-1]) + len(seg) + 2 <= chunk_size:
            merged_segments[-1] = f"{merged_segments[-1]}\n\n{seg}"
        else:
            merged_segments.append(seg)

    final_pieces: list[str] = []
    for seg in merged_segments:
        final_pieces.extend(_split_long_block(seg, chunk_size=chunk_size, overlap=overlap))

    chunks: list[ChunkRecord] = []
    for idx, piece in enumerate(final_pieces, start=1):
        if len(piece) < 20:
            continue
        sec_type = detect_section_type(piece, page.doc_type)
        header = (
            f"[Class {page.class_num} Mathematics | {page.book_name} | Part {page.part} | "
            f"{page.chapter_title} | Page {page.page_num} | {sec_type}]"
        )
        chunks.append(
            ChunkRecord(
                chunk_id=f"{page.doc_id}_ch{idx}",
                class_num=page.class_num,
                book_name=page.book_name,
                part=page.part,
                doc_type=page.doc_type,
                chapter_num=page.chapter_num,
                chapter_title=page.chapter_title,
                page_num=page.page_num,
                file_name=page.file_name,
                section_type=sec_type,
                text=piece,
                search_text=f"{header}\n{piece}",
            )
        )
    return chunks


def build_chunks(
    pages: Iterable[PageRecord],
    output_dir: Path | None = None,
    chunk_size: int = 1500,
    overlap: int = 220,
) -> list[ChunkRecord]:
    """Chunk all pages and optionally persist chunks.jsonl."""
    all_chunks: list[ChunkRecord] = []
    for page in pages:
        all_chunks.extend(chunk_page_record(page, chunk_size=chunk_size, overlap=overlap))

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        chunks_file = output_dir / "chunks.jsonl"
        with chunks_file.open("w", encoding="utf-8") as f:
            for ch in all_chunks:
                f.write(json.dumps(asdict(ch), ensure_ascii=False) + "\n")

    return all_chunks
