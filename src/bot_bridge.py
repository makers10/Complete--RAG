"""Telegram & WhatsApp webhook adapters connecting chat bots directly to MathsRAGPipeline."""

from __future__ import annotations

import os
import re
from html import escape as html_escape

from src.rag import MathsRAGPipeline

PREFIX_RE = re.compile(
    r"^(?:/class\s+(\d{1,2})\s+|/lang\s+(english|hinglish|hindi)\s+|/subject\s+(\w+)\s+)+",
    re.IGNORECASE,
)


def parse_bot_command(raw_text: str) -> tuple[str, int | None, str, str]:
    """Parse optional `/class 10`, `/lang hinglish`, `/subject science` prefixes from bot text."""
    text = (raw_text or "").strip()
    class_num: int | None = None
    language = "english"
    subject = "mathematics"

    while text.startswith("/"):
        m_cls = re.match(r"^/class\s+(\d{1,2})\b\s*", text, re.IGNORECASE)
        if m_cls:
            val = int(m_cls.group(1))
            if 1 <= val <= 12:
                class_num = val
            text = text[m_cls.end() :].strip()
            continue
        m_lang = re.match(r"^/lang\s+(english|hinglish|hindi)\b\s*", text, re.IGNORECASE)
        if m_lang:
            language = m_lang.group(1).lower()
            text = text[m_lang.end() :].strip()
            continue
        m_subj = re.match(r"^/subject\s+([a-z]+)\b\s*", text, re.IGNORECASE)
        if m_subj:
            subject = m_subj.group(1).lower()
            text = text[m_subj.end() :].strip()
            continue
        break

    return text, class_num, subject, language


def format_bot_reply(answer: str, sources: list[dict], max_chars: int = 3200) -> str:
    """Format a grounded RAG answer cleanly for messaging apps."""
    body = answer.strip()
    cites = []
    seen = set()
    for s in sources[:3]:
        tag = f"Class {s.get('class_num')} | {s.get('chapter_title')} | p.{s.get('page_num')}"
        if tag not in seen:
            seen.add(tag)
            cites.append(tag)
    footer = ("\n\nSources:\n" + "\n".join(f"- {c}" for c in cites)) if cites else ""
    combined = f"{body}{footer}"
    return combined[:max_chars]


def build_twiml_response(reply_text: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{html_escape(reply_text)}</Message></Response>'


def send_telegram_reply(chat_id: int | str, text: str) -> bool:
    """Optionally push a reply to Telegram Bot API if TELEGRAM_BOT_TOKEN is configured."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or not chat_id:
        return False
    import json
    import urllib.request

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.status == 200
    except Exception:
        return False


def answer_bot_message(
    rag: MathsRAGPipeline,
    question: str,
    class_num: int | None = None,
    language: str = "english",
) -> str:
    res = rag.ask(question=question, class_num=class_num, language=language, tutor_mode="simple")
    return format_bot_reply(res.answer, res.sources)
