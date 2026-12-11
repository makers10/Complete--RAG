"""Free vs. Pro tier configuration, SQLite quota tracking, and license/webhook upgrades."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import sqlite3
import time
from pathlib import Path

FREE_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-26b-a4b-it:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
)

PRO_MODELS: tuple[str, ...] = (
    "openai/gpt-4o-mini",
    "google/gemini-2.0-flash-001",
    "deepseek/deepseek-chat",
    "anthropic/claude-3.5-haiku",
)

TIER_LIMITS: dict[str, dict[str, int]] = {
    "free": {
        "ask": 15,
        "quiz": 2,
        "grade": 1,
        "worksheet": 1,
        "upload": 2,
    },
    "pro": {
        "ask": 500,
        "quiz": 50,
        "grade": 50,
        "worksheet": 50,
        "upload": 50,
    },
}


class QuotaExceededError(Exception):
    """Raised when a user reaches their daily Free/Pro quota."""


class ProTierRequiredError(Exception):
    """Raised when a Free-tier user requests a Pro-only model or feature."""


class TierManager:
    """SQLite-backed Free/Pro account plans, model gating, and daily usage counters."""

    def __init__(self, db_path: Path, pro_access_code: str = "NCERT-PRO-2026") -> None:
        self.db_path = db_path
        self.pro_access_code = pro_access_code.strip() or "NCERT-PRO-2026"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_plans (
                    client_id TEXT PRIMARY KEY,
                    plan TEXT NOT NULL DEFAULT 'free',
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_usage (
                    client_id TEXT NOT NULL,
                    day_iso TEXT NOT NULL,
                    action TEXT NOT NULL,
                    used_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (client_id, day_iso, action)
                )
                """
            )

    @staticmethod
    def clean_client_id(raw: str | None) -> str:
        val = (raw or "default_user").strip()
        return val[:80] if val else "default_user"

    @staticmethod
    def is_pro_model(model_name: str | None) -> bool:
        if not model_name:
            return False
        m = model_name.strip()
        if m in FREE_MODELS or m.endswith(":free"):
            return False
        return m in PRO_MODELS or not m.endswith(":free")

    def get_plan(self, client_id: str | None) -> str:
        cid = self.clean_client_id(client_id)
        with self._connect() as conn:
            row = conn.execute("SELECT plan FROM user_plans WHERE client_id = ?", (cid,)).fetchone()
        if row and row[0] in TIER_LIMITS:
            return str(row[0])
        return "free"

    def set_plan(self, client_id: str | None, plan: str) -> str:
        if plan not in TIER_LIMITS:
            raise ValueError("Plan must be 'free' or 'pro'.")
        cid = self.clean_client_id(client_id)
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_plans(client_id, plan, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(client_id) DO UPDATE SET plan=excluded.plan, updated_at=excluded.updated_at
                """,
                (cid, plan, now),
            )
        return plan

    def upgrade_with_code(self, client_id: str | None, license_key: str) -> dict:
        key = (license_key or "").strip()
        if key != self.pro_access_code:
            raise ValueError("Invalid Pro license key.")
        plan = self.set_plan(client_id, "pro")
        return self.status(client_id, _plan_override=plan)

    def check_model_allowed(self, client_id: str | None, model_name: str | None) -> None:
        plan = self.get_plan(client_id)
        if plan == "free" and self.is_pro_model(model_name):
            raise ProTierRequiredError(
                f"Model '{model_name}' requires the Pro Tier. Select a :free model or upgrade to Pro."
            )

    def check_quota(self, client_id: str | None, action: str) -> None:
        cid = self.clean_client_id(client_id)
        plan = self.get_plan(cid)
        limit = TIER_LIMITS[plan].get(action, 10)
        today = dt.date.today().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT used_count FROM daily_usage WHERE client_id = ? AND day_iso = ? AND action = ?",
                (cid, today, action),
            ).fetchone()
        used = int(row[0]) if row else 0
        if used >= limit:
            raise QuotaExceededError(
                f"Daily {plan.title()} quota reached for '{action}' ({used}/{limit}). "
                + ("Upgrade to Pro Tier for higher limits." if plan == "free" else "Resets tomorrow.")
            )

    def record_usage(self, client_id: str | None, action: str) -> int:
        cid = self.clean_client_id(client_id)
        today = dt.date.today().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_usage(client_id, day_iso, action, used_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(client_id, day_iso, action) DO UPDATE SET used_count = used_count + 1
                """,
                (cid, today, action),
            )
            row = conn.execute(
                "SELECT used_count FROM daily_usage WHERE client_id = ? AND day_iso = ? AND action = ?",
                (cid, today, action),
            ).fetchone()
        return int(row[0]) if row else 1

    def check_and_consume(self, client_id: str | None, action: str, model_name: str | None = None) -> str:
        plan = self.get_plan(client_id)
        if model_name is not None:
            self.check_model_allowed(client_id, model_name)
        self.check_quota(client_id, action)
        self.record_usage(client_id, action)
        return plan

    def status(self, client_id: str | None, _plan_override: str | None = None) -> dict:
        cid = self.clean_client_id(client_id)
        plan = _plan_override or self.get_plan(cid)
        limits = TIER_LIMITS[plan]
        today = dt.date.today().isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT action, used_count FROM daily_usage WHERE client_id = ? AND day_iso = ?",
                (cid, today),
            ).fetchall()
        used_map = {str(r[0]): int(r[1]) for r in rows}
        usage = {
            act: {
                "used": used_map.get(act, 0),
                "limit": lim,
                "remaining": max(0, lim - used_map.get(act, 0)),
            }
            for act, lim in limits.items()
        }
        return {
            "client_id": cid,
            "plan": plan,
            "limits": limits,
            "usage": usage,
            "free_models": list(FREE_MODELS),
            "pro_models": list(PRO_MODELS),
            "allowed_models": list(FREE_MODELS) if plan == "free" else list(FREE_MODELS) + list(PRO_MODELS),
        }

    @staticmethod
    def verify_razorpay_signature(body_bytes: bytes, signature: str, secret: str) -> bool:
        if not secret or not signature:
            return False
        expected = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())
