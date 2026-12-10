"""FastAPI server for NCERT RAG (Mathematics, Science, Uploaded Notes) with streaming, cache, and PDF export."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import PROJECT_ROOT, Settings, get_settings
from src.ocr_vision import LocalRapidOCR, OpenRouterVisionDescriber, extract_question_from_image
from src.rag import MathsRAGPipeline
from src.retriever import HybridRetriever
from src.subject_store import ALLOWED_SUBJECTS, SubjectStore, export_notes_pdf

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024

STATIC_DIR = PROJECT_ROOT / "static"
SubjectType = Literal["mathematics", "science", "notes"]


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    subject: SubjectType = "mathematics"
    class_num: int | None = Field(default=None, ge=1, le=12)
    class_mode: Literal["exact", "upto"] = "exact"
    top_k: int = Field(default=6, ge=1, le=15)
    model: str | None = None
    include_answers: bool = True
    tutor_mode: Literal["simple", "step_by_step", "hint", "quiz"] = "simple"
    history: list[HistoryMessage] | None = None
    use_cache: bool = True


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    subject: SubjectType = "mathematics"
    class_num: int | None = Field(default=None, ge=1, le=12)
    class_mode: Literal["exact", "upto"] = "exact"
    top_k: int = Field(default=6, ge=1, le=20)
    include_answers: bool = True


class ExportPdfRequest(BaseModel):
    title: str = Field(default="NCERT Study Notes", min_length=1, max_length=160)
    items: list[dict] = Field(..., min_length=1, max_length=50)


class QuizRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=500)
    subject: SubjectType = "mathematics"
    class_num: int | None = Field(default=None, ge=1, le=12)
    class_mode: Literal["exact", "upto"] = "exact"
    num_questions: int = Field(default=5, ge=3, le=10)
    top_k: int = Field(default=6, ge=1, le=15)
    model: str | None = None
    include_answers: bool = True


class AppState:
    settings: Settings
    store: SubjectStore | None = None
    retriever: HybridRetriever | None = None
    rag: MathsRAGPipeline | None = None
    pdf_map: dict[str, Path] = {}


state = AppState()


def load_pipeline(settings: Settings) -> None:
    state.settings = settings
    state.store = SubjectStore(settings=settings)
    state.retriever = state.store.retrievers.get("mathematics")
    state.rag = state.store.rags.get("mathematics")
    state.pdf_map = state.store.pdf_maps.get("mathematics", {})


def _get_rag(subject: str) -> MathsRAGPipeline:
    if state.store is not None and subject in state.store.rags:
        return state.store.rags[subject]
    if subject == "mathematics" and state.rag is not None:
        return state.rag
    raise HTTPException(
        status_code=503,
        detail=f"No index loaded for '{subject}'. Upload PDFs/notes for '{subject}' or run `python cli.py ingest`.",
    )


def _get_retriever(subject: str) -> HybridRetriever:
    if state.store is not None and subject in state.store.retrievers:
        return state.store.retrievers[subject]
    if subject == "mathematics" and state.retriever is not None:
        return state.retriever
    raise HTTPException(
        status_code=503,
        detail=f"No index loaded for '{subject}'. Upload PDFs/notes for '{subject}' first.",
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_pipeline(get_settings())
    yield


app = FastAPI(
    title="NCERT Multi-Subject RAG (Classes 1–12)",
    description="Hybrid FAISS + BM25 + OpenRouter Streaming RAG for Mathematics, Science, and Custom Notes",
    version="3.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_ui() -> FileResponse:
    index_html = STATIC_DIR / "index.html"
    if not index_html.exists():
        raise HTTPException(status_code=404, detail="UI files not found.")
    return FileResponse(index_html)


@app.get("/api/health")
def health(subject: SubjectType = "mathematics") -> dict:
    settings = getattr(state, "settings", None) or get_settings()
    subjects_info = state.store.subject_status() if state.store is not None else {}
    current = subjects_info.get(subject, {})
    index_info = current.get("index_info")
    manifest_summary = current.get("manifest")

    if index_info is None:
        info_path = settings.index_dir / "index_info.json"
        if info_path.exists():
            index_info = json.loads(info_path.read_text(encoding="utf-8"))
    if manifest_summary is None:
        manifest_path = settings.processed_dir / "manifest.json"
        if manifest_path.exists():
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_summary = {
                "total_pdfs": m.get("total_pdfs", 0),
                "total_pages": m.get("total_pages", 0),
                "classes": m.get("classes", []),
            }

    ready = (
        (state.store is not None and subject in state.store.rags)
        or (subject == "mathematics" and state.rag is not None)
    )
    rag_obj = state.store.rags.get(subject) if state.store is not None else state.rag
    if rag_obj is None and state.rag is not None:
        rag_obj = state.rag
    cache_stats = rag_obj.cache.stats().__dict__ if rag_obj is not None else None

    return {
        "status": "ready" if ready else "index_missing",
        "subject": subject,
        "subjects": subjects_info,
        "default_model": settings.openrouter_model,
        "has_api_key": bool(settings.openrouter_api_key),
        "index_info": index_info,
        "manifest": manifest_summary,
        "cache": cache_stats,
    }


@app.get("/api/subjects")
def list_subjects() -> dict:
    if state.store is not None:
        return {"subjects": state.store.subject_status()}
    return {"subjects": {s: {"ready": False} for s in ALLOWED_SUBJECTS}}


@app.get("/api/classes")
def list_classes(subject: SubjectType = "mathematics") -> dict:
    if state.store is not None:
        return {"subject": subject, "classes": state.store.list_classes(subject)}
    return {"subject": subject, "classes": []}


@app.get("/api/cache/stats")
def cache_stats() -> dict:
    rag_obj = state.rag or (next(iter(state.store.rags.values()), None) if state.store else None)
    if rag_obj is None:
        raise HTTPException(status_code=503, detail="RAG pipeline not initialized.")
    return rag_obj.cache.stats().__dict__


@app.delete("/api/cache")
def clear_cache() -> dict:
    rag_obj = state.rag or (next(iter(state.store.rags.values()), None) if state.store else None)
    if rag_obj is None:
        raise HTTPException(status_code=503, detail="RAG pipeline not initialized.")
    removed = rag_obj.cache.clear()
    return {"cleared": removed}


@app.get("/api/architecture-pdf")
def download_architecture_pdf() -> FileResponse:
    """Download the RAG system architecture PDF guide."""
    pdf_path = PROJECT_ROOT / "NCERT_Maths_RAG_Architecture.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Architecture PDF not found.")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="NCERT_Maths_RAG_Architecture.pdf",
        content_disposition_type="attachment",
    )


@app.get("/api/pdf/{file_name}")
def serve_pdf(file_name: str, subject: SubjectType = "mathematics") -> FileResponse:
    """Safely serve an indexed NCERT or uploaded PDF inline for page-level preview."""
    if "/" in file_name or "\\" in file_name or ".." in file_name:
        raise HTTPException(status_code=400, detail="Invalid PDF file name.")
    settings = getattr(state, "settings", None) or get_settings()

    if state.store is not None:
        resolved = state.store.resolve_pdf(subject, file_name)
        if resolved is not None:
            return FileResponse(resolved, media_type="application/pdf", filename=file_name)

    pdf_path = state.pdf_map.get(file_name)
    if pdf_path is None:
        raise HTTPException(status_code=404, detail="PDF not found in index.")
    try:
        resolved = pdf_path.resolve(strict=True)
        resolved.relative_to(settings.ncert_data_dir.resolve())
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="PDF path unavailable.")
    return FileResponse(resolved, media_type="application/pdf", filename=file_name)


@app.post("/api/upload")
async def upload_documents(
    subject: Literal["science", "notes"] = Form("notes"),
    class_num: int = Form(10, ge=1, le=12),
    files: list[UploadFile] = File(...),
) -> dict:
    """Upload PDF/TXT/MD study files for Science or Uploaded Notes and index immediately."""
    if state.store is None:
        state.store = SubjectStore(settings=getattr(state, "settings", None) or get_settings())
    payloads: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        if data:
            payloads.append((f.filename or "document.pdf", data))
    if not payloads:
        raise HTTPException(status_code=400, detail="No non-empty files uploaded.")
    try:
        result = state.store.ingest_uploaded_files(subject=subject, files=payloads, class_num=class_num)
        return {"status": "indexed", **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Upload indexing failed: {exc}") from exc


@app.post("/api/export-pdf")
def export_study_pdf(req: ExportPdfRequest) -> Response:
    """Export current Q&A study notes as a downloadable PDF."""
    pdf_bytes = export_notes_pdf(req.title, req.items)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="NCERT_Study_Notes.pdf"'},
    )


@app.post("/api/ocr-image")
async def ocr_question_image(
    file: UploadFile = File(...),
    use_vision: bool = Form(True),
) -> dict:
    """Extract math/science question text from an uploaded or pasted image."""
    ext = Path(file.filename or "photo.png").suffix.lower() or ".png"
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported image format. Upload PNG, JPG, or WebP.")
    data = await file.read()
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="Image must be non-empty and <= 10 MB.")

    settings = getattr(state, "settings", None) or get_settings()
    ocr_provider = state.store.get_ocr() if state.store is not None else LocalRapidOCR()
    if ocr_provider is None:
        ocr_provider = LocalRapidOCR()

    vision_provider = None
    if use_vision and settings.openrouter_api_key:
        vision_provider = (
            state.store._vision_provider
            if state.store is not None and state.store._vision_provider is not None
            else OpenRouterVisionDescriber(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                model=settings.vision_model,
            )
        )

    result = extract_question_from_image(
        image_bytes=data,
        ocr_provider=ocr_provider,
        vision_provider=vision_provider,
    )
    if not result["extracted_text"]:
        raise HTTPException(
            status_code=422,
            detail="Could not extract readable text from that image. Try a sharper crop or type the question.",
        )
    return result


@app.post("/api/quiz")
def create_interactive_quiz(req: QuizRequest) -> dict:
    """Generate a structured interactive MCQ exam grounded in NCERT books/notes."""
    rag = _get_rag(req.subject)
    try:
        return rag.generate_quiz(
            topic=req.topic,
            class_num=req.class_num,
            class_mode=req.class_mode,
            num_questions=req.num_questions,
            top_k=req.top_k,
            model=req.model,
            include_answers=req.include_answers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Quiz generation failed: {exc}") from exc


@app.post("/api/retrieve")
def retrieve(req: RetrieveRequest) -> dict:
    retriever = _get_retriever(req.subject)
    chunks = retriever.retrieve(
        query=req.query,
        top_k=req.top_k,
        class_num=req.class_num,
        class_mode=req.class_mode,
        include_answers=req.include_answers,
    )
    return {"subject": req.subject, "query": req.query, "count": len(chunks), "results": [ch.__dict__ for ch in chunks]}


@app.post("/api/ask")
def ask(req: AskRequest) -> dict:
    rag = _get_rag(req.subject)
    try:
        history_dicts = [m.model_dump() for m in req.history] if req.history else None
        res = rag.ask(
            question=req.question,
            class_num=req.class_num,
            class_mode=req.class_mode,
            top_k=req.top_k,
            model=req.model,
            include_answers=req.include_answers,
            tutor_mode=req.tutor_mode,
            history=history_dicts,
            use_cache=req.use_cache,
        )
        return {
            "subject": req.subject,
            "answer": res.answer,
            "sources": res.sources,
            "model_used": res.model_used,
            "class_filter": res.class_filter,
            "tutor_mode": res.tutor_mode,
            "cached": res.cached,
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"RAG query failed: {exc}") from exc


@app.post("/api/ask/stream")
def ask_stream(req: AskRequest) -> StreamingResponse:
    rag = _get_rag(req.subject)
    history_dicts = [m.model_dump() for m in req.history] if req.history else None

    def event_generator():
        try:
            for item in rag.ask_stream(
                question=req.question,
                class_num=req.class_num,
                class_mode=req.class_mode,
                top_k=req.top_k,
                model=req.model,
                include_answers=req.include_answers,
                tutor_mode=req.tutor_mode,
                history=history_dicts,
                use_cache=req.use_cache,
            ):
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'event': 'error', 'detail': str(exc)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
