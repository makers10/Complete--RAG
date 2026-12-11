"""SQLite mastery tracker & adaptive weak-topic revision engine."""

from __future__ import annotations

import datetime as dt
import sqlite3
import time
from pathlib import Path


class MasteryTracker:
    """Tracks per-topic quiz accuracy, readiness level, and daily study streaks."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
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
                CREATE TABLE IF NOT EXISTS topic_mastery (
                    subject TEXT NOT NULL,
                    class_num INTEGER NOT NULL,
                    topic TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    total_questions INTEGER NOT NULL DEFAULT 0,
                    total_correct INTEGER NOT NULL DEFAULT 0,
                    last_accuracy REAL NOT NULL DEFAULT 0.0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (subject, class_num, topic)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS study_days (
                    day_iso TEXT PRIMARY KEY
                )
                """
            )

    @staticmethod
    def _band(accuracy: float) -> str:
        if accuracy >= 80.0:
            return "mastered"
        if accuracy >= 50.0:
            return "improving"
        return "needs_work"

    def record_attempt(
        self,
        subject: str,
        class_num: int | None,
        topic: str,
        correct_count: int,
        total_count: int,
    ) -> dict:
        clean_topic = " ".join(topic.strip().split()) or "General Practice"
        cls_val = int(class_num or 0)
        total = max(1, int(total_count))
        correct = max(0, min(total, int(correct_count)))
        last_acc = round((correct / total) * 100.0, 1)
        now = time.time()
        today_iso = dt.date.today().isoformat()

        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO study_days(day_iso) VALUES (?)", (today_iso,))
            existing = conn.execute(
                """
                SELECT attempts, total_questions, total_correct
                FROM topic_mastery
                WHERE subject = ? AND class_num = ? AND topic = ?
                """,
                (subject, cls_val, clean_topic),
            ).fetchone()
            if existing is None:
                attempts = 1
                sum_q = total
                sum_c = correct
                conn.execute(
                    """
                    INSERT INTO topic_mastery(subject, class_num, topic, attempts, total_questions, total_correct, last_accuracy, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (subject, cls_val, clean_topic, attempts, sum_q, sum_c, last_acc, now),
                )
            else:
                attempts = int(existing[0]) + 1
                sum_q = int(existing[1]) + total
                sum_c = int(existing[2]) + correct
                conn.execute(
                    """
                    UPDATE topic_mastery
                    SET attempts = ?, total_questions = ?, total_correct = ?, last_accuracy = ?, updated_at = ?
                    WHERE subject = ? AND class_num = ? AND topic = ?
                    """,
                    (attempts, sum_q, sum_c, last_acc, now, subject, cls_val, clean_topic),
                )

        overall_acc = round((sum_c / sum_q) * 100.0, 1)
        return {
            "subject": subject,
            "class_num": cls_val,
            "topic": clean_topic,
            "attempts": attempts,
            "accuracy": overall_acc,
            "last_accuracy": last_acc,
            "band": self._band(overall_acc),
        }

    def _compute_streak(self, conn: sqlite3.Connection) -> int:
        rows = conn.execute("SELECT day_iso FROM study_days ORDER BY day_iso DESC").fetchall()
        if not rows:
            return 0
        days = {dt.date.fromisoformat(r[0]) for r in rows}
        cursor = dt.date.today()
        if cursor not in days:
            yesterday = cursor - dt.timedelta(days=1)
            if yesterday not in days:
                return 0
            cursor = yesterday
        streak = 0
        while cursor in days:
            streak += 1
            cursor -= dt.timedelta(days=1)
        return streak

    def summary(self, subject: str | None = None) -> dict:
        with self._connect() as conn:
            streak = self._compute_streak(conn)
            if subject:
                rows = conn.execute(
                    """
                    SELECT subject, class_num, topic, attempts, total_questions, total_correct, last_accuracy, updated_at
                    FROM topic_mastery
                    WHERE subject = ?
                    ORDER BY updated_at DESC
                    """,
                    (subject,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT subject, class_num, topic, attempts, total_questions, total_correct, last_accuracy, updated_at
                    FROM topic_mastery
                    ORDER BY updated_at DESC
                    """
                ).fetchall()

        topics = []
        tot_q = 0
        tot_c = 0
        for r in rows:
            q_cnt = int(r[4])
            c_cnt = int(r[5])
            tot_q += q_cnt
            tot_c += c_cnt
            acc = round((c_cnt / max(1, q_cnt)) * 100.0, 1)
            topics.append(
                {
                    "subject": r[0],
                    "class_num": int(r[1]),
                    "topic": r[2],
                    "attempts": int(r[3]),
                    "total_questions": q_cnt,
                    "total_correct": c_cnt,
                    "accuracy": acc,
                    "last_accuracy": float(r[6]),
                    "band": self._band(acc),
                }
            )

        overall = round((tot_c / tot_q) * 100.0, 1) if tot_q else 0.0
        weakest = sorted(topics, key=lambda t: (t["accuracy"], -t["total_questions"]))[0] if topics else None
        return {
            "streak_days": streak,
            "topics_attempted": len(topics),
            "total_questions": tot_q,
            "overall_accuracy": overall,
            "recommended_topic": weakest,
            "topics": topics,
        }
