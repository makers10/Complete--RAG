"""PDF ingestion and metadata extraction for NCERT Mathematics (Classes 1-12)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    fitz = None

from PyPDF2 import PdfReader

from src.ocr_vision import DiagramCache, LocalRapidOCR, OCRProvider, VisionProvider, enrich_page_text

NCERT_CODE_RE = re.compile(
    r"^([a-l])e([a-z]{2})(\d)(0\d|[1-9]\d|ps|an|a1|a2|sm)$",
    re.IGNORECASE,
)

CLASS_FALLBACK_RE = re.compile(r"class[\s_-]*(\d{1,2})", re.IGNORECASE)

BOOK_NAMES = {
    1: "Joyful Mathematics (Class 1)",
    2: "Joyful Mathematics (Class 2)",
    3: "Maths Mela (Class 3)",
    4: "Maths Mela (Class 4)",
    5: "Maths Mela (Class 5)",
    6: "Ganita Prakash (Class 6)",
    7: "Ganita Prakash (Class 7)",
    8: "Ganita Prakash (Class 8)",
    9: "Mathematics (Class 9)",
    10: "Mathematics (Class 10)",
    11: "Mathematics (Class 11)",
    12: "Mathematics (Class 12)",
}

NOISE_LINE_PATTERNS = [
    re.compile(r"^\s*reprint\s+\d{4}(?:-\d{2,4})?\s*$", re.IGNORECASE),
    re.compile(r"^\s*rationalised\s+\d{4}(?:-\d{2,4})?\s*$", re.IGNORECASE),
    re.compile(r"^\s*©?\s*ncert.*not\s+to\s+be\s+republished.*$", re.IGNORECASE),
    re.compile(r"^\s*not\s+to\s+be\s+republished\s*$", re.IGNORECASE),
    re.compile(r"^\s*mathematics\s*$", re.IGNORECASE),
    re.compile(r"^\s*\d{1,4}\s*$"),
]

# Private-Use Area (PUA) glyph mappings observed in NCERT PDF Symbol/MT-Extra fonts
MATH_GLYPH_MAP = str.maketrans(
    {
        "\uf020": " ",
        "\uf02b": "+",
        "\uf02c": ",",
        "\uf02d": "-",
        "\uf02e": ".",
        "\uf02f": "/",
        "\uf03d": "=",
        "\uf044": "Δ",
        "\uf070": "π",
        "\uf071": "θ",
        "\uf0a2": "′",
        "\uf0a3": "≤",
        "\uf0b0": "°",
        "\uf0b1": "±",
        "\uf0b3": "≥",
        "\uf0b4": "×",
        "\uf0b8": "÷",
        "\uf0b9": "≠",
        "\uf0bb": "≈",
        "\uf0d0": "∠",
        "\uf0d6": "√",
        "\uf0e6": "(",
        "\uf0e7": "",
        "\uf0e8": "(",
        "\uf0f6": ")",
        "\uf0f7": "",
        "\uf0f8": ")",
        "\uf8eb": "(",
        "\uf8ec": "",
        "\uf8ed": "(",
        "\uf8ee": "[",
        "\uf8ef": "",
        "\uf8f0": "[",
        "\uf8f6": ")",
        "\uf8f7": "",
        "\uf8f8": ")",
        "\uf8f9": "]",
        "\uf8fa": "",
        "\uf8fb": "]",
    }
)
PUA_LEFTOVER_RE = re.compile(r"[\ue000-\uf8ff]")

REAL_REPEATED_WORDS = {
    "baba", "bonbon", "cancan", "chacha", "coco", "couscous", "dada", "didi",
    "dodo", "gaga", "kaka", "lala", "mama", "murmur", "nana", "papa",
    "pawpaw", "pompom", "soso", "tata", "tutu", "yoyo", "iiii", "abcabc",
}
FAUX_BOLD_TOKEN_RE = re.compile(r"(?<![A-Za-z])([A-Za-z][A-Za-z'’\-]{1,})\1(?![A-Za-z])")
FAUX_BOLD_PUNCT_RE = re.compile(r"([A-Za-z]{2,}[,;:!?—–-])\1")


def dedupe_faux_bold(text: str) -> str:
    """Collapse overlapping PDF faux-bold/drop-shadow word duplications (e.g. LetLet -> Let)."""
    if not text:
        return ""
    out = FAUX_BOLD_PUNCT_RE.sub(r"\1", text)

    def _repl(match: re.Match[str]) -> str:
        full = match.group(0)
        half = match.group(1)
        if full.lower() in REAL_REPEATED_WORDS:
            return full
        return half

    out = FAUX_BOLD_TOKEN_RE.sub(_repl, out)
    # Fix doubled standalone 'aa' next to spaces when paired with faux-bold text
    out = re.sub(r"(?<=\s)aa(?=\s|$)", "a", out)
    out = re.sub(r"——+", "—", out)
    return out


def normalize_math_glyphs(text: str) -> str:
    """Convert NCERT Symbol/MT-Extra private-use font glyphs into clean Unicode math symbols."""
    if not text:
        return ""
    translated = text.translate(MATH_GLYPH_MAP)
    # Map any remaining Symbol-encoded Latin capitals (0xF041..0xF05A, excluding 0xF044=Δ)
    translated = re.sub(
        r"[\uf041-\uf05a]",
        lambda m: chr(ord(m.group(0)) - 0xF000),
        translated,
    )
    translated = PUA_LEFTOVER_RE.sub("", translated)
    return re.sub(r"[ \t]{2,}", " ", translated)


@dataclass(frozen=True)
class PdfMetadata:
    file_path: str
    file_name: str
    class_num: int
    book_name: str
    part: int
    doc_type: str  # chapter | answers | appendix | supplementary | prelims | other
    chapter_num: int | None
    chapter_label: str


@dataclass
class PageRecord:
    doc_id: str
    file_path: str
    file_name: str
    class_num: int
    book_name: str
    part: int
    doc_type: str
    chapter_num: int | None
    chapter_title: str
    page_num: int
    text: str


def parse_ncert_filename(pdf_path: Path) -> PdfMetadata:
    """Infer class, part, and document type from official NCERT PDF filenames."""
    stem = pdf_path.stem.lower()
    match = NCERT_CODE_RE.match(stem)
    if match:
        class_char, _book_code, part_str, suffix = match.groups()
        class_num = ord(class_char) - ord("a") + 1
        part = int(part_str)
        book_name = BOOK_NAMES.get(class_num, f"Mathematics (Class {class_num})")

        if suffix.isdigit():
            chapter_num = int(suffix)
            doc_type = "chapter"
            label = f"Chapter {chapter_num}"
        elif suffix == "an":
            chapter_num = None
            doc_type = "answers"
            label = "Answers"
        elif suffix in {"a1", "a2"}:
            chapter_num = None
            doc_type = "appendix"
            label = f"Appendix {suffix[1]}"
        elif suffix == "sm":
            chapter_num = None
            doc_type = "supplementary"
            label = "Supplementary Material"
        elif suffix == "ps":
            chapter_num = None
            doc_type = "prelims"
            label = "Prelims"
        else:
            chapter_num = None
            doc_type = "other"
            label = stem

        return PdfMetadata(
            file_path=str(pdf_path),
            file_name=pdf_path.name,
            class_num=class_num,
            book_name=book_name,
            part=part,
            doc_type=doc_type,
            chapter_num=chapter_num,
            chapter_label=label,
        )

    # Generic fallback for non-NCERT filenames
    class_match = CLASS_FALLBACK_RE.search(str(pdf_path))
    class_num = int(class_match.group(1)) if class_match else 0
    return PdfMetadata(
        file_path=str(pdf_path),
        file_name=pdf_path.name,
        class_num=class_num,
        book_name=BOOK_NAMES.get(class_num, "NCERT Mathematics"),
        part=1,
        doc_type="other",
        chapter_num=None,
        chapter_label=pdf_path.stem,
    )


def clean_page_text(raw_text: str) -> str:
    """Clean extracted PDF page text while preserving equations and math layout."""
    if not raw_text:
        return ""

    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = normalize_math_glyphs(text)
    text = dedupe_faux_bold(text)

    cleaned_lines: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue
        if any(pat.match(stripped) for pat in NOISE_LINE_PATTERNS):
            continue
        cleaned_lines.append(re.sub(r"[ \t]{2,}", " ", stripped))

    joined = "\n".join(cleaned_lines)
    # Rejoin words split across lines by hyphenation (letters only, not math minus)
    joined = re.sub(r"([A-Za-z]{2,})-\n([a-z]{2,})", r"\1\2", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def extract_chapter_title(first_page_text: str, meta: PdfMetadata) -> str:
    """Extract a readable chapter title from the opening page."""
    if meta.doc_type != "chapter":
        return meta.chapter_label

    lines = [ln.strip() for ln in first_page_text.split("\n") if ln.strip()]
    skip_re = re.compile(
        r"^(chapter\s*\d*|unit\s*\d*|\d{4}[a-z]+\d+|let\s+us|mathematics)$",
        re.IGNORECASE,
    )
    candidates: list[str] = []
    for line in lines[:12]:
        if skip_re.match(line):
            continue
        if len(line) < 3 or len(line) > 80:
            continue
        if re.fullmatch(r"[\d\W]+", line):
            continue
        # Chapter titles usually start with a capital letter or number+title
        if line[0].isalpha():
            candidates.append(line)
            break

    if candidates:
        title = dedupe_faux_bold(candidates[0])
        title = re.sub(r"^(?:Chapter|Unit)\s*\d*\s*[:\-]?\s*", "", title, flags=re.IGNORECASE).strip() or dedupe_faux_bold(candidates[0])
        title = re.sub(r"\s+\d{1,4}$", "", title).strip()
        title = re.sub(r"(?<=[A-Za-z])\d{1,4}$", "", title).strip()
        if title.isupper():
            title = title.title()
        # Avoid grabbing a full sentence
        if len(title.split()) <= 10:
            ch_num = meta.chapter_num
            if ch_num is not None and meta.class_num == 12 and meta.part == 2:
                ch_num = ch_num + 6
            base = f"Chapter {ch_num}: {title}" if ch_num else title
            if meta.part == 2 and meta.class_num in {7, 8, 9}:
                return f"Part 2 • {base}"
            return base
    return meta.chapter_label


def extract_pdf_pages(
    pdf_path: Path,
    ocr_provider: OCRProvider | None = None,
    vision_provider: VisionProvider | None = None,
    cache: DiagramCache | None = None,
    enable_ocr: bool = False,
    enable_vision: bool = False,
) -> list[str]:
    """Extract raw text per page using PyMuPDF (preferred) or PyPDF2 fallback, with optional OCR/Vision."""
    if fitz is not None:
        pages: list[str] = []
        with fitz.open(pdf_path) as doc:
            for idx, page in enumerate(doc, start=1):
                raw = page.get_text("text", sort=True)
                if enable_ocr or enable_vision:
                    cleaned = clean_page_text(raw)
                    enriched = enrich_page_text(
                        file_name=pdf_path.name,
                        page_num=idx,
                        cleaned_text=cleaned,
                        image_count=len(page.get_images(full=True)),
                        render_png_fn=lambda dpi, p=page: p.get_pixmap(dpi=dpi).tobytes("png"),
                        ocr_provider=ocr_provider,
                        vision_provider=vision_provider,
                        cache=cache,
                        enable_ocr=enable_ocr,
                        enable_vision=enable_vision,
                    )
                    pages.append(enriched)
                else:
                    pages.append(raw)
        return pages

    reader = PdfReader(str(pdf_path))
    return [page.extract_text() or "" for page in reader.pages]


def discover_pdfs(data_dir: Path, include_prelims: bool = False) -> list[tuple[Path, PdfMetadata]]:
    """Find and sort all NCERT PDFs under data_dir."""
    if not data_dir.exists():
        raise FileNotFoundError(f"NCERT data directory not found: {data_dir}")

    discovered: list[tuple[Path, PdfMetadata]] = []
    for pdf_path in sorted(data_dir.rglob("*.pdf")):
        meta = parse_ncert_filename(pdf_path)
        if not include_prelims and meta.doc_type == "prelims":
            continue
        discovered.append((pdf_path, meta))

    discovered.sort(
        key=lambda item: (
            item[1].class_num,
            item[1].part,
            0 if item[1].doc_type == "chapter" else 1,
            item[1].chapter_num or 999,
            item[1].file_name,
        )
    )
    return discovered


def ingest_pdfs(
    data_dir: Path,
    output_dir: Path,
    classes: Iterable[int] | None = None,
    include_prelims: bool = False,
    enable_ocr: bool = True,
    enable_vision: bool = False,
    ocr_provider: OCRProvider | None = None,
    vision_provider: VisionProvider | None = None,
) -> tuple[list[PageRecord], dict]:
    """Extract and clean all pages from NCERT Mathematics PDFs (with RapidOCR on sparse pages)."""
    allowed_classes = set(classes) if classes else None
    pdfs = discover_pdfs(data_dir, include_prelims=include_prelims)
    if allowed_classes is not None:
        pdfs = [item for item in pdfs if item[1].class_num in allowed_classes]

    output_dir.mkdir(parents=True, exist_ok=True)
    diagram_cache = DiagramCache(output_dir / "diagram_cache.json")
    active_ocr = ocr_provider if ocr_provider is not None else (LocalRapidOCR() if enable_ocr else None)

    pages_out: list[PageRecord] = []
    manifest_books: list[dict] = []

    for pdf_path, meta in pdfs:
        raw_pages = extract_pdf_pages(
            pdf_path,
            ocr_provider=active_ocr,
            vision_provider=vision_provider,
            cache=diagram_cache,
            enable_ocr=enable_ocr,
            enable_vision=enable_vision,
        )
        cleaned_pages = [clean_page_text(raw) for raw in raw_pages]

        first_non_empty = next((p for p in cleaned_pages if p), "")
        chapter_title = extract_chapter_title(first_non_empty, meta)

        kept_count = 0
        for idx, text in enumerate(cleaned_pages, start=1):
            if len(text) < 25:
                continue
            kept_count += 1
            pages_out.append(
                PageRecord(
                    doc_id=f"c{meta.class_num}_p{meta.part}_{pdf_path.stem}_pg{idx}",
                    file_path=meta.file_path,
                    file_name=meta.file_name,
                    class_num=meta.class_num,
                    book_name=meta.book_name,
                    part=meta.part,
                    doc_type=meta.doc_type,
                    chapter_num=meta.chapter_num,
                    chapter_title=chapter_title,
                    page_num=idx,
                    text=text,
                )
            )

        manifest_books.append(
            {
                **asdict(meta),
                "chapter_title": chapter_title,
                "total_pdf_pages": len(raw_pages),
                "indexed_pages": kept_count,
            }
        )

    diagram_cache.save()
    pages_file = output_dir / "pages.jsonl"
    with pages_file.open("w", encoding="utf-8") as f:
        for rec in pages_out:
            f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")

    manifest = {
        "source_dir": str(data_dir),
        "total_pdfs": len(manifest_books),
        "total_pages": len(pages_out),
        "classes": sorted({b["class_num"] for b in manifest_books if b["class_num"] > 0}),
        "books": manifest_books,
    }
    manifest_file = output_dir / "manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return pages_out, manifest
