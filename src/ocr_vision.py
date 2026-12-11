"""2-Tier OCR & Vision Diagram Pipeline: Local RapidOCR (ONNX) + OpenRouter Vision with disk cache."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Protocol

from openai import OpenAI

VISION_PROMPT = (
    "You are extracting mathematical content from an NCERT textbook page image. "
    "Concisely describe every diagram, geometric figure, clock, number line, fraction shading, "
    "chart, or table in plain text: include all vertex labels, measurements, numbers, equations, "
    "and relationships shown. Do not add fluff."
)

QUESTION_VISION_PROMPT = (
    "Transcribe the math or science question shown in this image accurately as plain text/LaTeX ($...$). "
    "Include all equations, numbers, options, and key labels from any diagram or figure. "
    "Output ONLY the transcribed question ready for a student tutor to solve."
)

ANSWER_SHEET_VISION_PROMPT = (
    "Transcribe EVERY handwritten or typed solution step in this student answer sheet faithfully "
    "using plain text and LaTeX ($...$). Preserve the student's exact numbers, signs, intermediate steps, "
    "units, and final answer even if the student made mistakes—do NOT correct their work while transcribing."
)


class OCRProvider(Protocol):
    def extract_text(self, png_bytes: bytes) -> str:
        ...


class VisionProvider(Protocol):
    def describe_image(self, png_bytes: bytes) -> str:
        ...


class DiagramCache:
    """Persistent JSON cache keyed by file_name::p{page_num} to avoid re-running OCR/Vision."""

    def __init__(self, cache_path: Path) -> None:
        self.cache_path = cache_path
        self._data: dict[str, dict[str, str]] = {}
        self._dirty = False
        if cache_path.exists():
            try:
                loaded = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data = loaded
            except (OSError, json.JSONDecodeError):
                self._data = {}

    @staticmethod
    def make_key(file_name: str, page_num: int) -> str:
        return f"{file_name}::p{page_num}"

    def get(self, file_name: str, page_num: int) -> dict[str, str]:
        return self._data.get(self.make_key(file_name, page_num), {})

    def update(self, file_name: str, page_num: int, ocr_text: str | None = None, vision_text: str | None = None) -> None:
        key = self.make_key(file_name, page_num)
        entry = dict(self._data.get(key, {}))
        if ocr_text is not None:
            entry["ocr"] = ocr_text
        if vision_text is not None:
            entry["vision"] = vision_text
        self._data[key] = entry
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self._dirty = False


class LocalRapidOCR:
    """Tier 1: Fast CPU ONNX OCR via rapidocr_onnxruntime."""

    def __init__(self) -> None:
        self._engine = None
        self._unavailable = False

    def _ensure_loaded(self) -> bool:
        if self._engine is not None:
            return True
        if self._unavailable:
            return False
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
            return True
        except Exception:
            self._unavailable = True
            return False

    def extract_text(self, png_bytes: bytes) -> str:
        if not png_bytes or not self._ensure_loaded():
            return ""
        try:
            result, _elapse = self._engine(png_bytes)
            if not result:
                return ""
            lines = [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
            return "\n".join(lines)
        except Exception:
            return ""


class OpenRouterVisionDescriber:
    """Tier 2: Multimodal OpenRouter VLM for diagram & figure captioning."""

    DEFAULT_MODELS = (
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "nvidia/nemotron-3.5-super-vl:free",
        "google/gemma-4-26b-a4b-it:free",
        "google/gemma-4-31b-it:free",
        "openrouter/free",
    )

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://openrouter.ai/api/v1",
        model: str | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url
        self.models = [model] + [m for m in self.DEFAULT_MODELS if m != model] if model else list(self.DEFAULT_MODELS)
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI | None:
        if not self.api_key:
            return None
        if self._client is None:
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=20.0,
                max_retries=0,
                default_headers={
                    "HTTP-Referer": "http://localhost:8000",
                    "X-Title": "NCERT Maths RAG Vision",
                },
            )
        return self._client

    def describe_image(self, png_bytes: bytes, prompt: str = VISION_PROMPT) -> str:
        client = self._get_client()
        if client is None or not png_bytes:
            return ""
        b64 = base64.b64encode(png_bytes).decode("ascii")
        data_url = f"data:image/png;base64,{b64}"

        for candidate in self.models:
            try:
                resp = client.chat.completions.create(
                    model=candidate,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        }
                    ],
                    max_tokens=1500,
                    temperature=0.1,
                )
                txt = (resp.choices[0].message.content or "").strip()
                if len(txt) >= 15:
                    return txt
            except Exception:
                continue
        return ""


def enrich_page_text(
    file_name: str,
    page_num: int,
    cleaned_text: str,
    image_count: int,
    render_png_fn,
    ocr_provider: OCRProvider | None = None,
    vision_provider: VisionProvider | None = None,
    cache: DiagramCache | None = None,
    enable_ocr: bool = True,
    enable_vision: bool = False,
) -> str:
    """Run Tier-1 OCR on low-text/scanned pages and optional Tier-2 Vision on diagram pages."""
    text = cleaned_text
    cached = cache.get(file_name, page_num) if cache is not None else {}

    # Tier 1: Local RapidOCR when PDF text extraction returned sparse text (< 80 chars)
    if enable_ocr and ocr_provider is not None and len(text) < 80:
        if "ocr" in cached:
            ocr_text = cached["ocr"]
        else:
            png_bytes = render_png_fn(180)
            ocr_text = ocr_provider.extract_text(png_bytes).strip()
            if cache is not None:
                cache.update(file_name, page_num, ocr_text=ocr_text)
        if ocr_text:
            text = f"{text}\n\n{ocr_text}".strip() if text else ocr_text

    # Tier 2: Vision captioning when page contains embedded diagrams/figures
    has_diagram = image_count >= 1 or "fig." in text.lower() or "figure" in text.lower()
    if enable_vision and vision_provider is not None and has_diagram:
        if "vision" in cached:
            vision_text = cached["vision"]
        else:
            png_bytes = render_png_fn(130)
            vision_text = vision_provider.describe_image(png_bytes).strip()
            if cache is not None:
                cache.update(file_name, page_num, vision_text=vision_text)
        if vision_text:
            text = f"{text}\n\n[Figure Description]\n{vision_text}".strip()

    return text


def _normalize_to_png(image_bytes: bytes) -> bytes:
    """Convert uploaded PNG/JPEG/WebP bytes to normalized RGB PNG bytes."""
    if not image_bytes:
        return b""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, format="PNG")
            return out.getvalue()
    except Exception:
        return image_bytes


def extract_question_from_image(
    image_bytes: bytes,
    ocr_provider: OCRProvider | None = None,
    vision_provider: VisionProvider | None = None,
    mode: str = "question",
) -> dict[str, str]:
    """Extract question text or handwritten student solution steps from a photo/screenshot."""
    png_bytes = _normalize_to_png(image_bytes)
    ocr_text = ocr_provider.extract_text(png_bytes).strip() if ocr_provider is not None else ""
    vision_prompt = ANSWER_SHEET_VISION_PROMPT if mode == "answer_sheet" else QUESTION_VISION_PROMPT

    vision_text = ""
    if vision_provider is not None:
        try:
            vision_text = vision_provider.describe_image(png_bytes, prompt=vision_prompt).strip()
        except TypeError:
            vision_text = vision_provider.describe_image(png_bytes).strip()

    if vision_text and ocr_text and len(ocr_text) >= 20 and vision_text.lower() not in ocr_text.lower():
        extracted = f"{vision_text}\n\n[OCR Text: {ocr_text}]" if len(vision_text) < 60 else vision_text
    else:
        extracted = vision_text or ocr_text

    return {
        "extracted_text": extracted.strip(),
        "ocr_text": ocr_text,
        "vision_text": vision_text,
    }
