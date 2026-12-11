"""Multi-subject index manager, custom PDF/text upload ingestion, and study-note PDF exporter."""

from __future__ import annotations

import html
import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

import pymupdf

from src.cache import AnswerCache
from src.chunker import ChunkRecord, build_chunks
from src.config import Settings
from src.indexer import SentenceTransformerEmbedder, TextEmbedder, build_hybrid_index
from src.ingest import PageRecord, clean_page_text, extract_pdf_pages
from src.ocr_vision import DiagramCache, LocalRapidOCR, OCRProvider, OpenRouterVisionDescriber, VisionProvider
from src.rag import ChatCompleter, MathsRAGPipeline
from src.retriever import CrossEncoderReranker, HybridRetriever, Reranker, clean_chapter_title

ALLOWED_SUBJECTS = ("mathematics", "science", "physics", "chemistry", "biology", "pyqs", "notes")
UPLOADABLE_SUBJECTS = tuple(s for s in ALLOWED_SUBJECTS if s != "mathematics")
ALLOWED_UPLOAD_EXTS = {".pdf", ".txt", ".md"}
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str) -> str:
    base = Path(name or "document.pdf").name
    cleaned = SAFE_NAME_RE.sub("_", base).strip("._")
    return cleaned or "document.pdf"


class SubjectStore:
    """Manages per-subject retrievers, RAG pipelines, uploads, and PDF indexing."""

    def __init__(
        self,
        settings: Settings,
        embedder: TextEmbedder | None = None,
        completer: ChatCompleter | None = None,
        cache: AnswerCache | None = None,
        reranker: Reranker | None = None,
        ocr_provider: OCRProvider | None = None,
        vision_provider: VisionProvider | None = None,
    ) -> None:
        self.settings = settings
        self._embedder = embedder
        self._reranker = reranker
        self._completer = completer
        self._ocr_provider = ocr_provider
        self._vision_provider = vision_provider
        self._cache = cache or AnswerCache(
            db_path=settings.cache_db_path,
            max_entries=settings.cache_max_entries,
            ttl_seconds=settings.cache_ttl_seconds,
            max_bytes=settings.cache_max_bytes,
        )
        self.retrievers: dict[str, HybridRetriever] = {}
        self.rags: dict[str, MathsRAGPipeline] = {}
        self.pdf_maps: dict[str, dict[str, Path]] = {}

        for subj in ALLOWED_SUBJECTS:
            self.reload_subject(subj)

    def _paths_for(self, subject: str) -> tuple[Path, Path, Path]:
        if subject == "mathematics":
            return self.settings.index_dir, self.settings.processed_dir, self.settings.ncert_data_dir
        idx_dir = self.settings.indexes_dir / subject / "index"
        data_dir = self.settings.indexes_dir / subject / "data"
        upload_dir = self.settings.uploads_dir / subject
        return idx_dir, data_dir, upload_dir

    def get_embedder(self) -> TextEmbedder:
        if self._embedder is None:
            self._embedder = SentenceTransformerEmbedder(self.settings.embedding_model)
        return self._embedder

    def get_ocr(self) -> OCRProvider | None:
        if not self.settings.enable_ocr:
            return None
        if self._ocr_provider is None:
            self._ocr_provider = LocalRapidOCR()
        return self._ocr_provider

    def get_vision(self) -> VisionProvider | None:
        if not self.settings.enable_vision:
            return None
        if self._vision_provider is None and self.settings.openrouter_api_key:
            self._vision_provider = OpenRouterVisionDescriber(
                api_key=self.settings.openrouter_api_key,
                base_url=self.settings.openrouter_base_url,
                model=self.settings.vision_model,
            )
        return self._vision_provider

    def _build_pdf_map(self, data_dir: Path, root_dir: Path) -> dict[str, Path]:
        mapping: dict[str, Path] = {}
        manifest_path = data_dir / "manifest.json"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                for b in manifest.get("books", []):
                    fname = b.get("file_name")
                    fpath = b.get("file_path")
                    if fname and fpath:
                        mapping[fname] = Path(fpath)
            except (OSError, json.JSONDecodeError):
                pass
        if not mapping and root_dir.exists():
            for pdf in root_dir.rglob("*.pdf"):
                mapping[pdf.name] = pdf
        return mapping

    def reload_subject(self, subject: str) -> bool:
        if subject not in ALLOWED_SUBJECTS:
            return False
        idx_dir, data_dir, root_dir = self._paths_for(subject)
        self.pdf_maps[subject] = self._build_pdf_map(data_dir, root_dir)
        if not (idx_dir / "faiss.index").exists():
            self.retrievers.pop(subject, None)
            self.rags.pop(subject, None)
            return False

        if self._reranker is None and self.settings.enable_reranker and isinstance(self.get_embedder(), SentenceTransformerEmbedder):
            self._reranker = CrossEncoderReranker(self.settings.reranker_model)

        retriever = HybridRetriever(
            index_dir=idx_dir,
            embedding_model_name=self.settings.embedding_model,
            embedder=self.get_embedder(),
            reranker=self._reranker,
            enable_reranker=self.settings.enable_reranker,
            reranker_model_name=self.settings.reranker_model,
        )
        # Share the loaded embedder instance across subjects
        self._embedder = retriever.embedder
        self.retrievers[subject] = retriever
        self.rags[subject] = MathsRAGPipeline(
            settings=self.settings,
            retriever=retriever,
            completer=self._completer,
            cache=self._cache,
            subject=subject,
        )
        return True

    def subject_status(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for subj in ALLOWED_SUBJECTS:
            idx_dir, data_dir, _ = self._paths_for(subj)
            info_path = idx_dir / "index_info.json"
            manifest_path = data_dir / "manifest.json"
            index_info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else None
            manifest = None
            if manifest_path.exists():
                m = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest = {
                    "total_pdfs": m.get("total_pdfs", 0),
                    "total_pages": m.get("total_pages", 0),
                    "classes": m.get("classes", []),
                }
            out[subj] = {
                "ready": subj in self.rags,
                "index_info": index_info,
                "manifest": manifest,
            }
        return out

    def list_classes(self, subject: str) -> list[dict]:
        _, data_dir, _ = self._paths_for(subject)
        manifest_path = data_dir / "manifest.json"
        if not manifest_path.exists():
            return []
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        by_class: dict[int, dict] = {}
        for b in manifest.get("books", []):
            c = int(b.get("class_num", 0) or 0)
            key = c if c > 0 else 0
            entry = by_class.setdefault(
                key,
                {
                    "class_num": key,
                    "book_name": b.get("book_name") or (f"Class {key}" if key > 0 else subject.title()),
                    "chapters": [],
                },
            )
            entry["chapters"].append(
                {
                    "chapter_num": (
                        int(b["chapter_num"]) + 6
                        if key == 12 and int(b.get("part", 1)) == 2 and b.get("chapter_num")
                        else b.get("chapter_num")
                    ),
                    "chapter_title": clean_chapter_title(
                        b.get("chapter_title", ""),
                        class_num=key,
                        part=int(b.get("part", 1)),
                        chapter_num=b.get("chapter_num"),
                    ),
                    "doc_type": b.get("doc_type", "chapter"),
                    "pages": b.get("indexed_pages", 0),
                    "file_name": b.get("file_name", ""),
                }
            )
        return [by_class[k] for k in sorted(by_class)]

    def resolve_pdf(self, subject: str, file_name: str) -> Path | None:
        if "/" in file_name or "\\" in file_name or ".." in file_name:
            return None
        _, _, root_dir = self._paths_for(subject)
        pdf_path = self.pdf_maps.get(subject, {}).get(file_name)
        if pdf_path is None:
            # Fallback across other subjects if requested directly
            for m in self.pdf_maps.values():
                if file_name in m:
                    pdf_path = m[file_name]
                    break
        if pdf_path is None:
            return None
        try:
            resolved = pdf_path.resolve(strict=True)
            allowed_roots = [self.settings.ncert_data_dir.resolve(), self.settings.uploads_dir.resolve()]
            if any(_is_within(resolved, root) for root in allowed_roots) or _is_within(resolved, root_dir.resolve()):
                return resolved
        except OSError:
            return None
        return None

    def ingest_uploaded_files(
        self,
        subject: str,
        files: Iterable[tuple[str, bytes]],
        class_num: int = 10,
    ) -> dict:
        """Save, extract, chunk, and incrementally index uploaded PDF/TXT/MD files."""
        if subject not in UPLOADABLE_SUBJECTS:
            raise ValueError(f"Uploads are supported for: {', '.join(UPLOADABLE_SUBJECTS)}.")

        idx_dir, data_dir, upload_dir = self._paths_for(subject)
        upload_dir.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)

        new_pages: list[PageRecord] = []
        new_books: list[dict] = []

        diagram_cache = DiagramCache(data_dir / "diagram_cache.json")
        ocr_prov = self.get_ocr()
        vision_prov = self.get_vision()

        for raw_name, content in files:
            safe_name = sanitize_filename(raw_name)
            ext = Path(safe_name).suffix.lower()
            if ext not in ALLOWED_UPLOAD_EXTS:
                raise ValueError(f"Unsupported file type '{ext}'. Allowed: .pdf, .txt, .md")
            target = upload_dir / safe_name
            target.write_bytes(content)

            if ext == ".pdf":
                raw_pages = extract_pdf_pages(
                    target,
                    ocr_provider=ocr_prov,
                    vision_provider=vision_prov,
                    cache=diagram_cache,
                    enable_ocr=self.settings.enable_ocr,
                    enable_vision=self.settings.enable_vision,
                )
            else:
                raw_pages = [content.decode("utf-8", errors="replace")]

            cleaned_pages = [clean_page_text(p) for p in raw_pages]
            kept = 0
            title = Path(safe_name).stem.replace("_", " ").title()
            for idx, txt in enumerate(cleaned_pages, start=1):
                if len(txt) < 20:
                    continue
                kept += 1
                new_pages.append(
                    PageRecord(
                        doc_id=f"{subject}_c{class_num}_{Path(safe_name).stem}_pg{idx}",
                        file_path=str(target),
                        file_name=safe_name,
                        class_num=class_num,
                        book_name=f"{subject.title()} (Class {class_num})",
                        part=1,
                        doc_type="chapter",
                        chapter_num=None,
                        chapter_title=title,
                        page_num=idx,
                        text=txt,
                    )
                )

            new_books.append(
                {
                    "file_path": str(target),
                    "file_name": safe_name,
                    "class_num": class_num,
                    "book_name": f"{subject.title()} (Class {class_num})",
                    "part": 1,
                    "doc_type": "chapter",
                    "chapter_num": None,
                    "chapter_label": title,
                    "chapter_title": title,
                    "total_pdf_pages": len(raw_pages),
                    "indexed_pages": kept,
                }
            )

        diagram_cache.save()
        if not new_pages:
            raise ValueError("No readable text found in uploaded files.")

        new_chunks = build_chunks(new_pages, output_dir=None)

        # Merge with existing chunks for this subject (replacing older chunks from same file_name)
        replaced_files = {b["file_name"] for b in new_books}
        merged_chunks: list[ChunkRecord] = []
        chunks_file = data_dir / "chunks.jsonl"
        if chunks_file.exists():
            with chunks_file.open("r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    if rec.get("file_name") not in replaced_files:
                        merged_chunks.append(ChunkRecord(**rec))
        merged_chunks.extend(new_chunks)

        with chunks_file.open("w", encoding="utf-8") as f:
            for ch in merged_chunks:
                f.write(json.dumps(asdict(ch), ensure_ascii=False) + "\n")

        manifest_file = data_dir / "manifest.json"
        existing_books: list[dict] = []
        if manifest_file.exists():
            old_m = json.loads(manifest_file.read_text(encoding="utf-8"))
            existing_books = [b for b in old_m.get("books", []) if b.get("file_name") not in replaced_files]
        all_books = existing_books + new_books
        manifest = {
            "source_dir": str(upload_dir),
            "total_pdfs": len(all_books),
            "total_pages": sum(int(b.get("indexed_pages", 0)) for b in all_books),
            "classes": sorted({int(b["class_num"]) for b in all_books if int(b.get("class_num", 0)) > 0}),
            "books": all_books,
        }
        manifest_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

        info = build_hybrid_index(
            chunks=merged_chunks,
            index_dir=idx_dir,
            embedding_model_name=self.settings.embedding_model,
            embedder=self.get_embedder(),
        )
        self.reload_subject(subject)
        return {"subject": subject, "uploaded_files": len(new_books), "total_chunks": info["total_chunks"]}

    def ingest_folder(self, subject: str, folder_path: Path, default_class: int = 10) -> dict:
        """Bulk-ingest all PDF/TXT/MD files in a local folder (inferring Class 1-12 from path if present)."""
        if subject not in UPLOADABLE_SUBJECTS:
            raise ValueError(f"Folder ingest supported for: {', '.join(UPLOADABLE_SUBJECTS)}.")
        root = Path(folder_path)
        if not root.exists() or not root.is_dir():
            raise ValueError(f"Folder does not exist: {folder_path}")

        files_by_class: dict[int, list[tuple[str, bytes]]] = {}
        for fpath in sorted(root.rglob("*")):
            if not fpath.is_file() or fpath.suffix.lower() not in ALLOWED_UPLOAD_EXTS:
                continue
            cls_match = re.search(r"class[\s_-]*(\d{1,2})", str(fpath.relative_to(root)), re.IGNORECASE)
            cls_num = int(cls_match.group(1)) if cls_match and 1 <= int(cls_match.group(1)) <= 12 else default_class
            files_by_class.setdefault(cls_num, []).append((fpath.name, fpath.read_bytes()))

        if not files_by_class:
            raise ValueError(f"No .pdf, .txt, or .md files found inside {folder_path}")

        total_files = 0
        total_chunks = 0
        for cls_num, payloads in sorted(files_by_class.items()):
            res = self.ingest_uploaded_files(subject=subject, files=payloads, class_num=cls_num)
            total_files += int(res["uploaded_files"])
            total_chunks = int(res["total_chunks"])
        return {"subject": subject, "uploaded_files": total_files, "total_chunks": total_chunks}


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _render_html_pdf_bytes(doc_html: str) -> bytes:
    """Render styled HTML into A4 PDF bytes via PyMuPDF Story."""
    import io

    story = pymupdf.Story(html=doc_html)
    bio = io.BytesIO()
    writer = pymupdf.DocumentWriter(bio)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (40, 42, -40, -42)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, pymupdf.Identity)
        writer.end_page()
    writer.close()
    return bio.getvalue()


def export_notes_pdf(title: str, items: list[dict]) -> bytes:
    """Render a student's Q&A session into a downloadable PDF using PyMuPDF Story."""
    blocks: list[str] = []
    for idx, item in enumerate(items, start=1):
        q = html.escape(str(item.get("question", "")).strip())
        a = html.escape(str(item.get("answer", "")).strip()).replace("\n", "<br>")
        meta = html.escape(str(item.get("meta", "")).strip())
        sources = item.get("sources") or []
        src_html = ""
        if sources:
            cites = ", ".join(
                html.escape(f"Class {s.get('class_num')} | {s.get('chapter_title')} | p.{s.get('page_num')}")
                for s in sources[:4]
            )
            src_html = f"<div class='src'><strong>Sources:</strong> {cites}</div>"
        blocks.append(
            f"<div class='qa'>"
            f"<div class='q'>Q{idx}. {q}</div>"
            f"<div class='meta'>{meta}</div>"
            f"<div class='a'>{a}</div>"
            f"{src_html}"
            f"</div>"
        )

    doc_html = f"""
    <!DOCTYPE html><html><head><meta charset="utf-8"><style>
      body {{ font-family: Helvetica, Arial, sans-serif; font-size: 9.8pt; line-height: 1.48; color: #18181b; }}
      .banner {{ background-color: #09090b; color: #fff; padding: 14px 18px; border-left: 5px solid #dc2626; margin-bottom: 14px; }}
      .banner h1 {{ margin: 0; font-size: 16pt; }}
      .qa {{ border: 1px solid #e4e4e7; border-left: 4px solid #dc2626; padding: 10px 12px; margin-bottom: 10px; }}
      .q {{ font-weight: bold; font-size: 10.5pt; color: #991b1b; margin-bottom: 3px; }}
      .meta {{ font-size: 8pt; color: #71717a; margin-bottom: 6px; }}
      .a {{ color: #18181b; }}
      .src {{ margin-top: 6px; font-size: 8pt; color: #52525b; background-color: #fafafa; padding: 4px 6px; }}
    </style></head><body>
      <div class="banner"><h1>{html.escape(title)}</h1></div>
      {''.join(blocks)}
    </body></html>
    """
    return _render_html_pdf_bytes(doc_html)


def export_worksheet_pdf(worksheet: dict, include_solutions: bool = False) -> bytes:
    """Render a print-ready Teacher Question Paper or Step-by-Step Solution Key PDF."""
    title = html.escape(str(worksheet.get("title") or "NCERT Practice Worksheet"))
    subtitle = "Teacher Solution & Marking Key" if include_solutions else "Student Question Paper"
    max_marks = int(worksheet.get("max_marks") or 0)
    time_mins = max(15, max_marks * 2 if max_marks else 30)
    questions = worksheet.get("questions") or []

    letters = ("A", "B", "C", "D")
    sec_blocks: list[str] = []
    for idx, q in enumerate(questions, start=1):
        sec = html.escape(str(q.get("section") or "Question"))
        marks = int(q.get("marks") or 1)
        prompt = html.escape(str(q.get("question") or "")).replace("\n", "<br>")
        opts = q.get("options") or []
        opts_html = ""
        if opts:
            opts_html = "<div class='opts'>" + " &nbsp;&nbsp; ".join(
                f"<strong>({letters[i]})</strong> {html.escape(str(o))}"
                for i, o in enumerate(opts[:4])
            ) + "</div>"

        sol_html = ""
        if include_solutions:
            ans = html.escape(str(q.get("answer") or "")).replace("\n", "<br>")
            cite = html.escape(str(q.get("citation") or ""))
            cite_html = f" <span class='cite'>[{cite}]</span>" if cite else ""
            sol_html = f"<div class='sol'><strong>Solution:</strong> {ans}{cite_html}</div>"

        sec_blocks.append(
            f"<div class='qcard'>"
            f"<div class='qhead'><span>Q{idx}. [{sec}]</span><span>[{marks} Mark{'s' if marks != 1 else ''}]</span></div>"
            f"<div class='qbody'>{prompt}</div>"
            f"{opts_html}{sol_html}"
            f"</div>"
        )

    doc_html = f"""
    <!DOCTYPE html><html><head><meta charset="utf-8"><style>
      body {{ font-family: Helvetica, Arial, sans-serif; font-size: 9.8pt; line-height: 1.48; color: #18181b; }}
      .banner {{ background-color: #09090b; color: #fff; padding: 14px 18px; border-left: 5px solid #dc2626; margin-bottom: 12px; }}
      .banner h1 {{ margin: 0 0 4px 0; font-size: 15pt; }}
      .sub {{ font-size: 9pt; color: #fecaca; }}
      .meta-bar {{ display: block; border-bottom: 1px solid #d4d4d8; padding-bottom: 6px; margin-bottom: 12px; font-size: 9pt; color: #3f3f46; }}
      .qcard {{ border: 1px solid #e4e4e7; border-left: 3px solid #dc2626; padding: 8px 11px; margin-bottom: 9px; page-break-inside: avoid; }}
      .qhead {{ font-weight: bold; color: #991b1b; font-size: 9.5pt; margin-bottom: 4px; }}
      .qbody {{ margin-bottom: 4px; }}
      .opts {{ font-size: 9pt; color: #27272a; margin-top: 4px; }}
      .sol {{ margin-top: 6px; background-color: #fef2f2; border-left: 3px solid #b91c1c; padding: 6px 8px; font-size: 9pt; }}
      .cite {{ color: #7f1d1d; font-size: 8pt; }}
    </style></head><body>
      <div class="banner">
        <h1>{title}</h1>
        <div class="sub">{subtitle}</div>
      </div>
      <div class="meta-bar">
        <strong>Subject:</strong> {html.escape(str(worksheet.get("subject", "mathematics")).title())} &nbsp;|&nbsp;
        <strong>Total Questions:</strong> {len(questions)} &nbsp;|&nbsp;
        <strong>Max Marks:</strong> {max_marks} &nbsp;|&nbsp;
        <strong>Suggested Time:</strong> {time_mins} mins
      </div>
      {''.join(sec_blocks)}
    </body></html>
    """
    return _render_html_pdf_bytes(doc_html)
