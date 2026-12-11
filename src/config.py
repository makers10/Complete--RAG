"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    openrouter_api_key: str
    openrouter_model: str
    openrouter_base_url: str
    ncert_data_dir: Path
    embedding_model: str
    index_dir: Path
    processed_dir: Path
    top_k: int
    cache_db_path: Path = PROJECT_ROOT / "data" / "answer_cache.db"
    cache_max_entries: int = 500
    cache_ttl_seconds: int = 30 * 24 * 3600
    cache_max_bytes: int = 25 * 1024 * 1024
    indexes_dir: Path = PROJECT_ROOT / "indexes"
    uploads_dir: Path = PROJECT_ROOT / "uploads"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    enable_reranker: bool = True
    enable_ocr: bool = True
    enable_vision: bool = False
    vision_model: str = "nvidia/nemotron-3.5-super-vl:free"
    pro_access_code: str = "NCERT-PRO-2026"
    razorpay_webhook_secret: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        processed = Path(os.getenv("PROCESSED_DIR", str(PROJECT_ROOT / "data")))
        return cls(
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            openrouter_model=os.getenv(
                "OPENROUTER_MODEL",
                "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            ).strip(),
            openrouter_base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip(),
            ncert_data_dir=Path(os.getenv("NCERT_DATA_DIR", r"C:\Users\mukul\OneDrive\Desktop\NCERT-Maths")),
            embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5").strip(),
            index_dir=Path(os.getenv("INDEX_DIR", str(PROJECT_ROOT / "index"))),
            processed_dir=processed,
            top_k=int(os.getenv("TOP_K", "6")),
            cache_db_path=Path(os.getenv("CACHE_DB_PATH", str(processed / "answer_cache.db"))),
            cache_max_entries=int(os.getenv("CACHE_MAX_ENTRIES", "500")),
            cache_ttl_seconds=int(os.getenv("CACHE_TTL_DAYS", "30")) * 24 * 3600,
            cache_max_bytes=int(os.getenv("CACHE_MAX_MB", "25")) * 1024 * 1024,
            indexes_dir=Path(os.getenv("INDEXES_DIR", str(PROJECT_ROOT / "indexes"))),
            uploads_dir=Path(os.getenv("UPLOADS_DIR", str(PROJECT_ROOT / "uploads"))),
            reranker_model=os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2").strip(),
            enable_reranker=os.getenv("ENABLE_RERANKER", "true").strip().lower() in {"1", "true", "yes"},
            enable_ocr=os.getenv("ENABLE_OCR", "true").strip().lower() in {"1", "true", "yes"},
            enable_vision=os.getenv("ENABLE_VISION", "false").strip().lower() in {"1", "true", "yes"},
            vision_model=os.getenv("VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free").strip(),
            pro_access_code=os.getenv("PRO_ACCESS_CODE", "NCERT-PRO-2026").strip(),
            razorpay_webhook_secret=os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip(),
        )


def get_settings() -> Settings:
    return Settings.from_env()
