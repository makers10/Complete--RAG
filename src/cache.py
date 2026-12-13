"""Bounded SQLite answer cache with TTL expiry and automatic LRU eviction."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CacheStats:
    entries: int
    max_entries: int
    ttl_seconds: int
    max_bytes: int
    db_bytes: int


class AnswerCache:
    """Thread-safe SQLite LRU+TTL cache that auto-evicts oldest entries before filling up."""

    def __init__(
        self,
        db_path: Path,
        max_entries: int = 500,
        ttl_seconds: int = 30 * 24 * 3600,
        max_bytes: int = 25 * 1024 * 1024,
    ) -> None:
        self.db_path = db_path
        self.max_entries = max(1, max_entries)
        self.ttl_seconds = max(1, ttl_seconds)
        self.max_bytes = max(64 * 1024, max_bytes)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS qa_cache (
                        cache_key TEXT PRIMARY KEY,
                        question TEXT NOT NULL,
                        answer TEXT NOT NULL,
                        sources_json TEXT NOT NULL,
                        model_used TEXT NOT NULL,
                        class_filter INTEGER,
                        tutor_mode TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        last_accessed_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_qa_cache_lru ON qa_cache(last_accessed_at)"
                )
        except sqlite3.Error:
            pass

    @staticmethod
    def make_key(
        question: str,
        class_num: int | None,
        class_mode: str,
        tutor_mode: str,
        include_answers: bool,
        model: str,
        subject: str = "mathematics",
        language: str = "english",
    ) -> str:
        normalized = " ".join(question.lower().split())
        payload = json.dumps(
            ["v4", subject, language, normalized, class_num, class_mode, tutor_mode, include_answers, model],
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, cache_key: str) -> dict | None:
        """Return cached entry if fresh, updating last_accessed_at; fails open on errors."""
        now = time.time()
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT answer, sources_json, model_used, class_filter, tutor_mode, created_at
                    FROM qa_cache
                    WHERE cache_key = ?
                    """,
                    (cache_key,),
                ).fetchone()
                if row is None:
                    return None
                answer, sources_json, model_used, class_filter, tutor_mode, created_at = row
                if now - float(created_at) > self.ttl_seconds:
                    conn.execute("DELETE FROM qa_cache WHERE cache_key = ?", (cache_key,))
                    return None
                conn.execute(
                    "UPDATE qa_cache SET last_accessed_at = ? WHERE cache_key = ?",
                    (now, cache_key),
                )
                return {
                    "answer": answer,
                    "sources": json.loads(sources_json),
                    "model_used": model_used,
                    "class_filter": class_filter,
                    "tutor_mode": tutor_mode,
                }
        except (sqlite3.Error, json.JSONDecodeError):
            return None

    def set(
        self,
        cache_key: str,
        question: str,
        answer: str,
        sources: list[dict],
        model_used: str,
        class_filter: int | None,
        tutor_mode: str,
    ) -> None:
        """Store entry and automatically evict expired + least-recently-used rows if full."""
        now = time.time()
        cutoff = now - self.ttl_seconds
        try:
            with self._connect() as conn:
                # 1. Purge expired entries first
                conn.execute("DELETE FROM qa_cache WHERE created_at < ?", (cutoff,))

                # 2. Enforce max_entries using LRU eviction
                count_row = conn.execute("SELECT COUNT(*) FROM qa_cache").fetchone()
                current_count = int(count_row[0]) if count_row else 0
                if current_count >= self.max_entries:
                    to_delete = current_count - self.max_entries + 1
                    conn.execute(
                        """
                        DELETE FROM qa_cache
                        WHERE cache_key IN (
                            SELECT cache_key FROM qa_cache
                            ORDER BY last_accessed_at ASC
                            LIMIT ?
                        )
                        """,
                        (to_delete,),
                    )

                # 3. Enforce max_bytes budget if database file grew too large
                if self.db_path.exists() and self.db_path.stat().st_size > self.max_bytes:
                    conn.execute(
                        """
                        DELETE FROM qa_cache
                        WHERE cache_key IN (
                            SELECT cache_key FROM qa_cache
                            ORDER BY last_accessed_at ASC
                            LIMIT MAX(1, (SELECT COUNT(*) / 4 FROM qa_cache))
                        )
                        """
                    )

                conn.execute(
                    """
                    INSERT OR REPLACE INTO qa_cache (
                        cache_key, question, answer, sources_json,
                        model_used, class_filter, tutor_mode, created_at, last_accessed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cache_key,
                        question,
                        answer,
                        json.dumps(sources, ensure_ascii=False),
                        model_used,
                        class_filter,
                        tutor_mode,
                        now,
                        now,
                    ),
                )
        except sqlite3.Error:
            # Fail open: cache write failure must never block answering
            pass

    def clear(self) -> int:
        try:
            with self._connect() as conn:
                cur = conn.execute("DELETE FROM qa_cache")
                return cur.rowcount or 0
        except sqlite3.Error:
            return 0

    def stats(self) -> CacheStats:
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT COUNT(*) FROM qa_cache").fetchone()
                count = int(row[0]) if row else 0
        except sqlite3.Error:
            count = 0
        db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        return CacheStats(
            entries=count,
            max_entries=self.max_entries,
            ttl_seconds=self.ttl_seconds,
            max_bytes=self.max_bytes,
            db_bytes=db_bytes,
        )
