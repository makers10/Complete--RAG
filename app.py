"""FastAPI server for NCERT Mathematics (Classes 1-12) RAG with streaming, cache, and PDF viewer."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import PROJECT_ROOT, Settings, get_settings
from src.rag import MathsRAGPipeline
from src.retriever import HybridRetriever, clean_chapter_title

STATIC_DIR = PROJECT_ROOT / "static"


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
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
    class_num: int | None = Field(default=None, ge=1, le=12)
    class_mode: Literal["exact", "upto"] = "exact"
    top_k: int = Field(default=6, ge=1, le=20)
    include_answers: bool = True


class AppState:
    settings: Settings
    retriever: HybridRetriever | None = None
    rag: MathsRAGPipeline | None = None
    pdf_map: dict[str, Path] = {}


state = AppState()


def _build_pdf_map(settings: Settings) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    manifest_path = settings.processed_dir / "manifest.json"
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
    if not mapping and settings.ncert_data_dir.exists():
        for pdf in settings.ncert_data_dir.rglob("*.pdf"):
            mapping[pdf.name] = pdf
    return mapping


def load_pipeline(settings: Settings) -> None:
    state.settings = settings
    state.pdf_map = _build_pdf_map(settings)
    index_file = settings.index_dir / "faiss.index"
    if index_file.exists():
        state.retriever = HybridRetriever(
            index_dir=settings.index_dir,
            embedding_model_name=settings.embedding_model,
        )
        state.rag = MathsRAGPipeline(settings=settings, retriever=state.retriever)
    else:
        state.retriever = None
        state.rag = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_pipeline(get_settings())
    yield


app = FastAPI(
    title="NCERT Maths RAG (Classes 1–12)",
    description="Hybrid FAISS + BM25 + OpenRouter Streaming RAG for NCERT Mathematics",
    version="2.0.0",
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
def health() -> dict:
    settings = getattr(state, "settings", None) or get_settings()
    info_path = settings.index_dir / "index_info.json"
    manifest_path = settings.processed_dir / "manifest.json"
    index_info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else None
    manifest_summary = None
    if manifest_path.exists():
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_summary = {
            "total_pdfs": m.get("total_pdfs", 0),
            "total_pages": m.get("total_pages", 0),
            "classes": m.get("classes", []),
        }
    cache_stats = state.rag.cache.stats().__dict__ if state.rag is not None else None
    return {
        "status": "ready" if state.rag is not None else "index_missing",
        "default_model": settings.openrouter_model,
        "has_api_key": bool(settings.openrouter_api_key),
        "index_info": index_info,
        "manifest": manifest_summary,
        "cache": cache_stats,
    }


@app.get("/api/classes")
def list_classes() -> dict:
    settings = getattr(state, "settings", None) or get_settings()
    manifest_path = settings.processed_dir / "manifest.json"
    if not manifest_path.exists():
        return {"classes": []}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_class: dict[int, dict] = {}
    for b in manifest.get("books", []):
        c = b.get("class_num", 0)
        if c <= 0:
            continue
        entry = by_class.setdefault(
            c,
            {
                "class_num": c,
                "book_name": b.get("book_name", f"Class {c}"),
                "chapters": [],
            },
        )
        entry["chapters"].append(
            {
                "chapter_num": b.get("chapter_num"),
                "chapter_title": clean_chapter_title(b.get("chapter_title", "")),
                "doc_type": b.get("doc_type"),
                "pages": b.get("indexed_pages", 0),
            }
        )
    return {"classes": [by_class[k] for k in sorted(by_class)]}


@app.get("/api/cache/stats")
def cache_stats() -> dict:
    if state.rag is None:
        raise HTTPException(status_code=503, detail="RAG pipeline not initialized.")
    return state.rag.cache.stats().__dict__


@app.delete("/api/cache")
def clear_cache() -> dict:
    if state.rag is None:
        raise HTTPException(status_code=503, detail="RAG pipeline not initialized.")
    removed = state.rag.cache.clear()
    return {"cleared": removed}


@app.get("/api/pdf/{file_name}")
def serve_pdf(file_name: str) -> FileResponse:
    """Safely serve an indexed NCERT PDF inline for page-level preview."""
    if "/" in file_name or "\\" in file_name or ".." in file_name:
        raise HTTPException(status_code=400, detail="Invalid PDF file name.")
    settings = getattr(state, "settings", None) or get_settings()
    if not state.pdf_map:
        state.pdf_map = _build_pdf_map(settings)
    pdf_path = state.pdf_map.get(file_name)
    if pdf_path is None:
        raise HTTPException(status_code=404, detail="PDF not found in NCERT index.")
    try:
        resolved = pdf_path.resolve(strict=True)
        allowed_root = settings.ncert_data_dir.resolve()
        resolved.relative_to(allowed_root)
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="PDF path unavailable.")
    return FileResponse(resolved, media_type="application/pdf", filename=file_name)


@app.post("/api/retrieve")
def retrieve(req: RetrieveRequest) -> dict:
    if state.retriever is None:
        raise HTTPException(status_code=503, detail="Index not built yet. Run `python cli.py ingest`.")
    chunks = state.retriever.retrieve(
        query=req.query,
        top_k=req.top_k,
        class_num=req.class_num,
        class_mode=req.class_mode,
        include_answers=req.include_answers,
    )
    return {"query": req.query, "count": len(chunks), "results": [ch.__dict__ for ch in chunks]}


@app.post("/api/ask")
def ask(req: AskRequest) -> dict:
    if state.rag is None:
        raise HTTPException(status_code=503, detail="Index not built yet. Run `python cli.py ingest`.")
    try:
        history_dicts = [m.model_dump() for m in req.history] if req.history else None
        res = state.rag.ask(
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
    if state.rag is None:
        raise HTTPException(status_code=503, detail="Index not built yet. Run `python cli.py ingest`.")
    history_dicts = [m.model_dump() for m in req.history] if req.history else None

    def event_generator():
        try:
            for item in state.rag.ask_stream(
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
