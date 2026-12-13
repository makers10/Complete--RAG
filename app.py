"""FastAPI server for NCERT RAG (Mathematics, Science, Uploaded Notes) with streaming, cache, and PDF export."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.bot_bridge import answer_bot_message, build_twiml_response, parse_bot_command, send_telegram_reply
from src.config import PROJECT_ROOT, Settings, get_settings
from src.mastery import MasteryTracker
from src.ocr_vision import LocalRapidOCR, OpenRouterVisionDescriber, extract_question_from_image
from src.rag import MathsRAGPipeline
from src.retriever import HybridRetriever
from src.subject_store import ALLOWED_SUBJECTS, SubjectStore, export_notes_pdf, export_worksheet_pdf
from src.tiers import ProTierRequiredError, QuotaExceededError, TierManager

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024

STATIC_DIR = PROJECT_ROOT / "static"
SubjectType = Literal["mathematics", "science", "physics", "chemistry", "biology", "pyqs", "notes"]
UploadSubjectType = Literal["science", "physics", "chemistry", "biology", "pyqs", "notes"]
LanguageType = Literal["english", "hinglish", "hindi"]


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
    tutor_mode: Literal["simple", "step_by_step", "hint", "quiz", "research"] = "simple"
    language: LanguageType = "english"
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
    language: LanguageType = "english"


class MasteryRecordRequest(BaseModel):
    subject: SubjectType = "mathematics"
    class_num: int | None = Field(default=None, ge=1, le=12)
    topic: str = Field(..., min_length=1, max_length=200)
    correct_count: int = Field(..., ge=0, le=50)
    total_count: int = Field(..., ge=1, le=50)


class WorksheetRequest(BaseModel):
    topics: str = Field(..., min_length=2, max_length=500)
    subject: SubjectType = "mathematics"
    class_num: int | None = Field(default=None, ge=1, le=12)
    num_mcq: int = Field(default=4, ge=0, le=15)
    num_short: int = Field(default=3, ge=0, le=10)
    num_long: int = Field(default=2, ge=0, le=6)
    difficulty: Literal["easy", "board", "challenge"] = "board"
    model: str | None = None
    language: LanguageType = "english"


class WorksheetPdfRequest(BaseModel):
    worksheet: dict
    include_solutions: bool = False


class FolderIngestRequest(BaseModel):
    subject: UploadSubjectType = "science"
    folder_path: str = Field(..., min_length=2, max_length=500)
    default_class: int = Field(default=10, ge=1, le=12)


class TierUpgradeRequest(BaseModel):
    license_key: str = Field(..., min_length=3, max_length=120)


class AppState:
    settings: Settings
    store: SubjectStore | None = None
    mastery: MasteryTracker | None = None
    tiers: TierManager | None = None
    retriever: HybridRetriever | None = None
    rag: MathsRAGPipeline | None = None
    pdf_map: dict[str, Path] = {}


state = AppState()


def _get_mastery() -> MasteryTracker:
    settings = getattr(state, "settings", None) or get_settings()
    if state.mastery is None:
        state.mastery = MasteryTracker(settings.processed_dir / "mastery.db")
    return state.mastery


def _get_tiers() -> TierManager:
    settings = getattr(state, "settings", None) or get_settings()
    if state.tiers is None:
        state.tiers = TierManager(
            settings.processed_dir / "usage_tiers.db",
            pro_access_code=settings.pro_access_code,
        )
    return state.tiers


def _client_id(request: Request) -> str:
    return TierManager.clean_client_id(request.headers.get("X-Client-Id"))


def _enforce_tier(
    request: Request,
    action: str,
    model: str | None = None,
    consume: bool = True,
) -> tuple[str, str]:
    cid = _client_id(request)
    tm = _get_tiers()
    try:
        tm.check_model_allowed(cid, model)
        tm.check_quota(cid, action)
        if consume:
            tm.record_usage(cid, action)
        return cid, tm.get_plan(cid)
    except ProTierRequiredError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except QuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


def load_pipeline(settings: Settings) -> None:
    state.settings = settings
    state.store = SubjectStore(settings=settings)
    state.mastery = MasteryTracker(settings.processed_dir / "mastery.db")
    state.tiers = TierManager(
        settings.processed_dir / "usage_tiers.db",
        pro_access_code=settings.pro_access_code,
    )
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
def health(request: Request, subject: SubjectType = "mathematics") -> dict:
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
        "tier": _get_tiers().status(_client_id(request)),
    }


@app.get("/api/tier")
def get_tier_status(request: Request) -> dict:
    """Return current Free/Pro plan, allowed models, and today's quota counters."""
    return _get_tiers().status(_client_id(request))


@app.post("/api/tier/upgrade")
def upgrade_tier(req: TierUpgradeRequest, request: Request) -> dict:
    """Activate Pro Tier using a valid Pro license key."""
    try:
        return _get_tiers().upgrade_with_code(_client_id(request), req.license_key)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/tier/downgrade")
def downgrade_tier(request: Request) -> dict:
    """Switch client back to Free Tier."""
    cid = _client_id(request)
    _get_tiers().set_plan(cid, "free")
    return _get_tiers().status(cid)


@app.post("/api/webhook/razorpay")
async def razorpay_billing_webhook(request: Request) -> dict:
    """Razorpay payment.captured webhook to upgrade a student/tutor to Pro automatically."""
    settings = getattr(state, "settings", None) or get_settings()
    body = await request.body()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not settings.razorpay_webhook_secret:
        raise HTTPException(status_code=503, detail="RAZORPAY_WEBHOOK_SECRET not configured.")
    if not TierManager.verify_razorpay_signature(body, sig, settings.razorpay_webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid Razorpay webhook signature.")
    payload = json.loads(body.decode("utf-8"))
    event = payload.get("event", "")
    notes = (
        payload.get("payload", {})
        .get("payment", {})
        .get("entity", {})
        .get("notes", {})
    )
    target_cid = TierManager.clean_client_id(notes.get("client_id"))
    if event in {"payment.captured", "subscription.charged"}:
        _get_tiers().set_plan(target_cid, "pro")
        return {"ok": True, "upgraded": target_cid, "plan": "pro"}
    return {"ok": True, "ignored_event": event}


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


def _check_admin_key(request: Request) -> None:
    import os

    configured = os.getenv("ADMIN_API_KEY", "").strip()
    if configured and request.headers.get("X-Admin-Key", "").strip() != configured:
        raise HTTPException(status_code=403, detail="Admin API key required.")


@app.delete("/api/cache")
def clear_cache(request: Request) -> dict:
    _check_admin_key(request)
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
    request: Request,
    subject: UploadSubjectType = Form("notes"),
    class_num: int = Form(10, ge=1, le=12),
    files: list[UploadFile] = File(...),
) -> dict:
    """Upload PDF/TXT/MD study files for Science, Physics, Chemistry, Biology, PYQs, or Notes."""
    _enforce_tier(request, action="upload")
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


@app.post("/api/ingest-folder")
def ingest_local_folder(req: FolderIngestRequest, request: Request) -> dict:
    """Bulk-index a local folder of NCERT Science, Physics, Chemistry, Biology, or Board PYQ PDFs."""
    _check_admin_key(request)
    if state.store is None:
        state.store = SubjectStore(settings=getattr(state, "settings", None) or get_settings())
    try:
        res = state.store.ingest_folder(
            subject=req.subject,
            folder_path=Path(req.folder_path),
            default_class=req.default_class,
        )
        return {"status": "indexed", **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Folder ingestion failed: {exc}") from exc


@app.post("/api/export-pdf")
def export_study_pdf(req: ExportPdfRequest) -> Response:
    """Export current Q&A study notes as a downloadable PDF."""
    pdf_bytes = export_notes_pdf(req.title, req.items)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="NCERT_Study_Notes.pdf"'},
    )


def _get_image_providers(use_vision: bool):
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
    return ocr_provider, vision_provider


async def _read_valid_image(file: UploadFile) -> bytes:
    ext = Path(file.filename or "photo.png").suffix.lower() or ".png"
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported image format. Upload PNG, JPG, or WebP.")
    data = await file.read()
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="Image must be non-empty and <= 10 MB.")
    return data


@app.post("/api/ocr-image")
async def ocr_question_image(
    file: UploadFile = File(...),
    use_vision: bool = Form(True),
) -> dict:
    """Extract math/science question text from an uploaded or pasted image."""
    data = await _read_valid_image(file)
    ocr_provider, vision_provider = _get_image_providers(use_vision)
    result = extract_question_from_image(
        image_bytes=data,
        ocr_provider=ocr_provider,
        vision_provider=vision_provider,
        mode="question",
    )
    if not result["extracted_text"]:
        raise HTTPException(
            status_code=422,
            detail="Could not extract readable text from that image. Try a sharper crop or type the question.",
        )
    return result


@app.post("/api/grade-answer")
async def grade_student_answer(
    request: Request,
    file: UploadFile | None = File(default=None),
    student_text: str = Form(""),
    question: str = Form(""),
    max_marks: int = Form(4, ge=1, le=10),
    subject: SubjectType = Form("mathematics"),
    class_num: int | None = Form(None),
    language: LanguageType = Form("english"),
    model: str | None = Form(None),
) -> dict:
    """Grade a student's handwritten solution photo (or pasted work) using CBSE step-marking rules."""
    _, plan = _enforce_tier(request, action="grade", model=model, consume=False)
    if plan == "free" and max_marks > 5:
        raise HTTPException(status_code=403, detail="Grading >5-mark answers requires Pro Tier.")
    rag = _get_rag(subject)
    extracted_work = student_text.strip()
    if file is not None:
        data = await _read_valid_image(file)
        ocr_provider, vision_provider = _get_image_providers(True)
        res = extract_question_from_image(
            image_bytes=data,
            ocr_provider=ocr_provider,
            vision_provider=vision_provider,
            mode="answer_sheet",
        )
        extracted_work = res["extracted_text"] or extracted_work
    if not extracted_work:
        raise HTTPException(status_code=400, detail="Upload an answer sheet photo or paste student solution steps.")
    try:
        graded = rag.grade_answer_sheet(
            student_work=extracted_work,
            question=question,
            max_marks=max_marks,
            class_num=class_num,
            language=language,
            model=model,
        )
        _get_tiers().record_usage(_client_id(request), "grade")
        return graded
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Answer grading failed: {exc}") from exc


@app.get("/api/mastery")
def get_mastery(subject: SubjectType | None = None) -> dict:
    """Return per-topic quiz mastery accuracy, streak days, and weak-topic recommendation."""
    return _get_mastery().summary(subject=subject)


@app.post("/api/mastery/record")
def record_mastery(req: MasteryRecordRequest) -> dict:
    """Record a completed quiz attempt and return updated topic mastery."""
    entry = _get_mastery().record_attempt(
        subject=req.subject,
        class_num=req.class_num,
        topic=req.topic,
        correct_count=req.correct_count,
        total_count=req.total_count,
    )
    return {"entry": entry, "summary": _get_mastery().summary()}


@app.post("/api/worksheet")
def create_worksheet(req: WorksheetRequest, request: Request) -> dict:
    """Generate a Teacher Question Paper + Step-by-Step Solution Key grounded in NCERT."""
    cid, plan = _enforce_tier(request, action="worksheet", model=req.model, consume=False)
    total_requested = req.num_mcq + req.num_short + req.num_long
    if plan == "free" and total_requested > 10:
        raise HTTPException(status_code=403, detail="Free Tier worksheets support up to 10 questions. Upgrade to Pro for full-length papers.")
    rag = _get_rag(req.subject)
    if total_requested == 0:
        raise HTTPException(status_code=400, detail="Select at least 1 question across MCQ/Short/Long sections.")
    try:
        ws = rag.generate_worksheet(
            topics=req.topics,
            class_num=req.class_num,
            num_mcq=req.num_mcq,
            num_short=req.num_short,
            num_long=req.num_long,
            difficulty=req.difficulty,
            model=req.model,
            language=req.language,
        )
        _get_tiers().record_usage(cid, "worksheet")
        return ws
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Worksheet generation failed: {exc}") from exc


@app.post("/api/worksheet/pdf")
def download_worksheet_pdf(req: WorksheetPdfRequest) -> Response:
    """Render Question Paper or Teacher Solution Key as a print-ready PDF."""
    pdf_bytes = export_worksheet_pdf(req.worksheet, include_solutions=req.include_solutions)
    fname = "NCERT_Solution_Key.pdf" if req.include_solutions else "NCERT_Question_Paper.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/manifest.webmanifest")
def serve_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def serve_service_worker() -> Response:
    sw_path = STATIC_DIR / "sw.js"
    return Response(
        content=sw_path.read_text(encoding="utf-8"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.post("/api/webhook/telegram")
async def telegram_webhook(request: Request) -> dict:
    """Telegram Bot API webhook accepting `/class 10 /lang hinglish <question>` updates."""
    payload = await request.json()
    msg = payload.get("message") or payload.get("edited_message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    raw_text = (msg.get("text") or msg.get("caption") or "").strip()
    if not raw_text:
        return {"ok": True, "reply": "Send any NCERT question (optional: /class 10 /lang hinglish)."}

    question, class_num, subject, language = parse_bot_command(raw_text)
    if not question:
        return {"ok": True, "reply": "Send your question after optional /class or /lang flags."}
    rag = _get_rag(subject if subject in ALLOWED_SUBJECTS else "mathematics")
    reply = answer_bot_message(rag=rag, question=question, class_num=class_num, language=language)
    sent = send_telegram_reply(chat_id, reply) if chat_id else False
    return {"ok": True, "reply": reply, "telegram_sent": sent}


@app.get("/api/webhook/whatsapp")
def whatsapp_verify(request: Request) -> PlainTextResponse:
    """Meta WhatsApp Cloud API webhook verification challenge."""
    import os

    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge", "")
    expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "ncert-rag-verify")
    if mode == "subscribe" and token == expected:
        return PlainTextResponse(challenge)
    raise HTTPException(status_code=403, detail="Verification token mismatch.")


@app.post("/api/webhook/whatsapp")
async def whatsapp_webhook(request: Request) -> Response:
    """WhatsApp webhook (supports Twilio form-encoded `Body` and Meta Cloud JSON payloads)."""
    ctype = (request.headers.get("content-type") or "").lower()
    raw_text = ""
    is_twilio = "application/x-www-form-urlencoded" in ctype or "multipart/form-data" in ctype
    if is_twilio:
        form = await request.form()
        raw_text = str(form.get("Body") or "").strip()
    else:
        data = await request.json()
        raw_text = str(data.get("text") or "").strip()
        if not raw_text:
            try:
                raw_text = data["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"].strip()
            except (KeyError, IndexError, TypeError):
                raw_text = ""

    if not raw_text:
        reply = "Send your NCERT Maths or Science question (e.g. /class 10 /lang hinglish Bayes Theorem)."
    else:
        question, class_num, subject, language = parse_bot_command(raw_text)
        rag = _get_rag(subject if subject in ALLOWED_SUBJECTS else "mathematics")
        reply = answer_bot_message(rag=rag, question=question or raw_text, class_num=class_num, language=language)

    if is_twilio:
        return Response(content=build_twiml_response(reply), media_type="application/xml")
    return Response(content=json.dumps({"status": "ok", "reply": reply}), media_type="application/json")


@app.post("/api/quiz")
def create_interactive_quiz(req: QuizRequest, request: Request) -> dict:
    """Generate a structured interactive MCQ exam grounded in NCERT books/notes."""
    cid, _ = _enforce_tier(request, action="quiz", model=req.model, consume=False)
    rag = _get_rag(req.subject)
    try:
        quiz = rag.generate_quiz(
            topic=req.topic,
            class_num=req.class_num,
            class_mode=req.class_mode,
            num_questions=req.num_questions,
            top_k=req.top_k,
            model=req.model,
            include_answers=req.include_answers,
            language=req.language,
        )
        _get_tiers().record_usage(cid, "quiz")
        return quiz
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
def ask(req: AskRequest, request: Request) -> dict:
    cid, _ = _enforce_tier(request, action="ask", model=req.model, consume=False)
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
            language=req.language,
        )
        if not res.cached and res.sources:
            _get_tiers().record_usage(cid, "ask")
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
def ask_stream(req: AskRequest, request: Request) -> StreamingResponse:
    cid, _ = _enforce_tier(request, action="ask", model=req.model, consume=False)
    rag = _get_rag(req.subject)
    history_dicts = [m.model_dump() for m in req.history] if req.history else None

    def event_generator():
        has_sources = False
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
                language=req.language,
            ):
                if item.get("event") == "sources":
                    has_sources = bool(item.get("sources"))
                if item.get("event") == "done" and not item.get("cached") and has_sources:
                    _get_tiers().record_usage(cid, "ask")
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'event': 'error', 'detail': str(exc)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
