"""OpenRouter-powered NCERT Mathematics RAG pipeline with streaming, history, tutor modes, and LRU+TTL cache."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Iterator, Protocol

from openai import OpenAI

from src.cache import AnswerCache
from src.config import Settings
from src.retriever import HybridRetriever, RetrievedChunk

STOPWORDS = {
    "what", "is", "are", "the", "a", "an", "in", "of", "for", "to", "and", "or",
    "how", "explain", "define", "state", "prove", "solve", "find", "me", "with",
    "example", "examples", "formula", "formulas", "theorem", "statement", "proof",
    "easy", "way", "give", "ncert", "class", "difference", "between", "about",
}

TUTOR_MODE_INSTRUCTIONS = {
    "simple": (
        "Structure your response so any student can understand it easily:\n"
        "1. **Easy Intuition:** Start with 2-3 plain-English sentences explaining why it works.\n"
        "2. **NCERT Statement & Formula:** Give the exact statement and formula in LaTeX (`$...$`, `$$...$$`).\n"
        "3. **Step-by-Step Worked Example:** Walk through a clear example.\n"
        "4. **Citations:** Cite `[Class X | Chapter Title | Page Y]`."
    ),
    "step_by_step": (
        "Act as a patient step-by-step problem solver:\n"
        "1. **Given & Formula:** State what is given and the exact NCERT formula/theorem.\n"
        "2. **Numbered Steps:** Show every substitution and algebraic step clearly in LaTeX (`$...$`, `$$...$$`).\n"
        "3. **Final Answer & Verification:** Highlight the final answer clearly and cite `[Class X | Chapter Title | Page Y]`."
    ),
    "hint": (
        "Guide the student WITHOUT giving away the final numerical answer:\n"
        "1. **Relevant NCERT Concept/Formula:** Point to the exact theorem or formula (`$...$`).\n"
        "2. **Step-by-Step Hints (Hint 1, Hint 2, Hint 3):** Show how to set up the problem so the student can finish it.\n"
        "3. **Check Prompt & Citation:** Invite them to share their attempt and cite `[Class X | Chapter Title | Page Y]`."
    ),
    "quiz": (
        "Create a focused **5-Question MCQ Practice Quiz** strictly grounded in the NCERT excerpts:\n"
        "- Number questions **Q1** through **Q5** with 4 options **(A), (B), (C), (D)** each (using LaTeX math `$...$`).\n"
        "- Include a collapsible/clear **Answer Key & 1-Line Explanations** section at the very end.\n"
        "- Cite `[Class X | Chapter Title | Page Y]`."
    ),
}

BASE_SYSTEM_PROMPT = """You are a friendly, expert NCERT & Study Tutor for Classes 1 to 12.
Answer the student's question strictly using the provided textbook/notes excerpts and prior conversation context.

Rules:
- Ground definitions, statements, formulas, and examples in the provided excerpts.
- Format all math/science formulas cleanly using LaTeX: inline math with $...$ and display equations with $$...$$.
- If a topic belongs to a different class than the student's filter (shown in the excerpts), politely note which class covers it and still explain it in full.
- Only say something is missing if none of the provided excerpts cover the topic."""


class ChatCompleter(Protocol):
    def complete(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        ...


class StreamingCompleter(Protocol):
    def complete(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        ...

    def stream(self, messages: list[dict[str, str]], model: str, temperature: float) -> Iterator[str]:
        ...


class OpenRouterCompleter:
    """Calls OpenRouter chat completions (sync + streaming) via the OpenAI Python SDK."""

    def __init__(self, api_key: str, base_url: str = "https://openrouter.ai/api/v1") -> None:
        if not api_key:
            raise ValueError("OPENROUTER_API_KEY is missing. Set it in .env.")
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=15.0,
            max_retries=0,
            default_headers={
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "NCERT Maths RAG",
            },
        )

    def complete(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        response = self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=1600,
        )
        content = (response.choices[0].message.content or "").strip()
        if len(content) < 100:
            raise RuntimeError(
                f"Model {model} returned empty/incomplete content (len={len(content)}, finish_reason={response.choices[0].finish_reason})."
            )
        return content

    def stream(self, messages: list[dict[str, str]], model: str, temperature: float) -> Iterator[str]:
        response = self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=1600,
            stream=True,
        )
        for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            piece = getattr(delta, "content", None)
            if piece:
                yield piece


@dataclass
class RAGResponse:
    answer: str
    sources: list[dict]
    model_used: str
    class_filter: int | None
    tutor_mode: str = "simple"
    cached: bool = False


def format_context(chunks: list[RetrievedChunk], max_chunks: int = 4, max_chars: int = 900) -> str:
    """Format top retrieved chunks into concise textbook excerpts for fast LLM generation."""
    blocks: list[str] = []
    for i, ch in enumerate(chunks[:max_chunks], start=1):
        snippet = ch.text[:max_chars].strip()
        blocks.append(
            f"--- Excerpt {i} [Class {ch.class_num} | {ch.chapter_title} | "
            f"Page {ch.page_num} | {ch.section_type} | File: {ch.file_name}] ---\n{snippet}"
        )
    return "\n\n".join(blocks)


def parse_quiz_json(raw_text: str) -> list[dict]:
    """Parse structured MCQ list from an LLM response (handles markdown code fences)."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    start_obj = cleaned.find("{")
    start_arr = cleaned.find("[")
    if start_arr != -1 and (start_obj == -1 or start_arr < start_obj):
        end_arr = cleaned.rfind("]")
        if end_arr > start_arr:
            cleaned = cleaned[start_arr : end_arr + 1]
    elif start_obj != -1:
        end_obj = cleaned.rfind("}")
        if end_obj > start_obj:
            cleaned = cleaned[start_obj : end_obj + 1]

    try:
        data = json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        # Escape raw LaTeX backslashes (\sqrt, \frac, \theta, \pi) while preserving JSON \n, \r, \uXXXX
        repaired = re.sub(r'\\(?!["\\/nru]|(?:t|f|b)(?![a-zA-Z]))', r"\\\\", cleaned)
        data = json.loads(repaired, strict=False)
    raw_items = data.get("questions", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])

    normalized: list[dict] = []
    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or "").strip()
        opts = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
        if not q_text or len(opts) < 2:
            continue
        while len(opts) < 4:
            opts.append("None of the above")
        opts = opts[:4]
        try:
            correct_idx = int(item.get("correct_index", 0))
        except (TypeError, ValueError):
            correct_idx = 0
        correct_idx = max(0, min(3, correct_idx))
        normalized.append(
            {
                "id": idx,
                "question": q_text,
                "options": opts,
                "correct_index": correct_idx,
                "explanation": str(item.get("explanation") or "Check the cited NCERT page.").strip(),
                "citation": str(item.get("citation") or "").strip(),
            }
        )
    return normalized


def _key_terms(question: str) -> list[str]:
    words = re.findall(r"[a-z]{3,}", question.lower())
    return [w for w in words if w not in STOPWORDS]


def _term_coverage(question: str, chunks: list[RetrievedChunk]) -> float:
    terms = _key_terms(question)
    if not terms or not chunks:
        return 1.0
    combined = " ".join(c.text.lower() for c in chunks)
    hits = sum(1 for t in terms if t in combined)
    return hits / len(terms)


def _is_retryable_error(exc: Exception) -> bool:
    err_msg = str(exc).lower()
    return any(
        tok in err_msg
        for tok in ("402", "429", "insufficient credits", "empty/incomplete", "empty content", "timed out", "timeout")
    )


class MathsRAGPipeline:
    """End-to-end hybrid retrieval + OpenRouter generation pipeline with caching & streaming."""

    def __init__(
        self,
        settings: Settings,
        retriever: HybridRetriever | None = None,
        completer: ChatCompleter | None = None,
        cache: AnswerCache | None = None,
        subject: str = "mathematics",
    ) -> None:
        self.settings = settings
        self.subject = subject
        self.retriever = retriever or HybridRetriever(
            index_dir=settings.index_dir,
            embedding_model_name=settings.embedding_model,
        )
        self.completer = completer or OpenRouterCompleter(
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
        )
        self.cache = cache or AnswerCache(
            db_path=settings.cache_db_path,
            max_entries=settings.cache_max_entries,
            ttl_seconds=settings.cache_ttl_seconds,
            max_bytes=settings.cache_max_bytes,
        )

    def _candidate_models(self, requested_model: str | None) -> list[str]:
        chosen = (requested_model or self.settings.openrouter_model).strip()
        fallback_models = [
            chosen,
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "google/gemma-4-26b-a4b-it:free",
            "google/gemma-4-31b-it:free",
            "openrouter/free",
        ]
        seen: set[str] = set()
        return [m for m in fallback_models if not (m in seen or seen.add(m))]

    def _retrieve_with_fallback(
        self,
        question: str,
        class_num: int | None,
        class_mode: str,
        top_k: int,
        include_answers: bool,
    ) -> tuple[list[RetrievedChunk], str]:
        chunks = self.retriever.retrieve(
            query=question,
            top_k=top_k,
            class_num=class_num,
            class_mode=class_mode,
            include_answers=include_answers,
        )
        cross_class_note = ""
        if class_num is not None and _term_coverage(question, chunks) < 0.85:
            global_chunks = self.retriever.retrieve(
                query=question,
                top_k=top_k,
                class_num=None,
                class_mode="exact",
                include_answers=include_answers,
            )
            if _term_coverage(question, global_chunks) > _term_coverage(question, chunks):
                chunks = global_chunks
                found_classes = sorted({c.class_num for c in chunks if c.class_num > 0})
                cross_class_note = (
                    f"\nNote: The student filtered for Class {class_num}, but this topic appears in "
                    f"NCERT Class {', '.join(map(str, found_classes))}. Mention that clearly and explain it in full."
                )
        return chunks, cross_class_note

    def _build_messages(
        self,
        question: str,
        chunks: list[RetrievedChunk],
        class_num: int | None,
        cross_class_note: str,
        tutor_mode: str,
        history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        mode_guide = TUTOR_MODE_INSTRUCTIONS.get(tutor_mode, TUTOR_MODE_INSTRUCTIONS["simple"])
        system_content = f"{BASE_SYSTEM_PROMPT}\nSubject Focus: {self.subject.title()}\n\n{mode_guide}"
        messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]

        if history:
            for msg in history[-6:]:
                role = msg.get("role", "")
                content = (msg.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:800]})

        class_hint = f"Target Level: Class {class_num}" if class_num else "Target Level: Classes 1-12"
        context_text = format_context(chunks)
        user_message = (
            f"{class_hint}{cross_class_note}\n\n"
            f"NCERT Textbook Excerpts:\n{context_text}\n\n"
            f"Student Question: {question}"
        )
        messages.append({"role": "user", "content": user_message})
        return messages

    def _search_query_with_history(self, question: str, history: list[dict[str, str]] | None) -> str:
        """Augment short follow-up questions with the last user topic for accurate retrieval."""
        if not history or len(question.split()) >= 7:
            return question
        last_user = next((m.get("content", "") for m in reversed(history) if m.get("role") == "user"), "")
        if not last_user:
            return question
        return f"{last_user} {question}".strip()

    def ask(
        self,
        question: str,
        class_num: int | None = None,
        class_mode: str = "exact",
        top_k: int | None = None,
        model: str | None = None,
        include_answers: bool = True,
        temperature: float = 0.2,
        tutor_mode: str = "simple",
        history: list[dict[str, str]] | None = None,
        use_cache: bool = True,
    ) -> RAGResponse:
        k = top_k or self.settings.top_k
        candidates = self._candidate_models(model)
        primary_model = candidates[0]
        can_cache = use_cache and not history

        cache_key = ""
        if can_cache:
            cache_key = AnswerCache.make_key(
                question=question,
                class_num=class_num,
                class_mode=class_mode,
                tutor_mode=tutor_mode,
                include_answers=include_answers,
                model=primary_model,
                subject=self.subject,
            )
            hit = self.cache.get(cache_key)
            if hit is not None:
                return RAGResponse(
                    answer=hit["answer"],
                    sources=hit["sources"],
                    model_used=hit["model_used"],
                    class_filter=hit["class_filter"],
                    tutor_mode=hit["tutor_mode"],
                    cached=True,
                )

        retrieval_query = self._search_query_with_history(question, history)
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=retrieval_query,
            class_num=class_num,
            class_mode=class_mode,
            top_k=k,
            include_answers=include_answers,
        )

        if not chunks:
            return RAGResponse(
                answer="No matching excerpts were found in the indexed NCERT Mathematics books for that filter.",
                sources=[],
                model_used=primary_model,
                class_filter=class_num,
                tutor_mode=tutor_mode,
            )

        messages = self._build_messages(
            question=question,
            chunks=chunks,
            class_num=class_num,
            cross_class_note=cross_class_note,
            tutor_mode=tutor_mode,
            history=history,
        )

        last_err: Exception | None = None
        answer = ""
        chosen_model = primary_model
        for candidate in candidates:
            try:
                answer = self.completer.complete(
                    messages=messages,
                    model=candidate,
                    temperature=temperature,
                )
                chosen_model = candidate
                break
            except Exception as exc:
                last_err = exc
                if not _is_retryable_error(exc):
                    raise
        else:
            if last_err is not None:
                raise last_err

        sources_dicts = [asdict(ch) for ch in chunks]
        if can_cache and len(answer) >= 100:
            self.cache.set(
                cache_key=cache_key,
                question=question,
                answer=answer,
                sources=sources_dicts,
                model_used=chosen_model,
                class_filter=class_num,
                tutor_mode=tutor_mode,
            )

        return RAGResponse(
            answer=answer,
            sources=sources_dicts,
            model_used=chosen_model,
            class_filter=class_num,
            tutor_mode=tutor_mode,
            cached=False,
        )

    def ask_stream(
        self,
        question: str,
        class_num: int | None = None,
        class_mode: str = "exact",
        top_k: int | None = None,
        model: str | None = None,
        include_answers: bool = True,
        temperature: float = 0.2,
        tutor_mode: str = "simple",
        history: list[dict[str, str]] | None = None,
        use_cache: bool = True,
    ) -> Iterator[dict]:
        """Yield `sources` immediately (~57ms), then stream `token` chunks, then `done`."""
        k = top_k or self.settings.top_k
        candidates = self._candidate_models(model)
        primary_model = candidates[0]
        can_cache = use_cache and not history

        cache_key = ""
        if can_cache:
            cache_key = AnswerCache.make_key(
                question=question,
                class_num=class_num,
                class_mode=class_mode,
                tutor_mode=tutor_mode,
                include_answers=include_answers,
                model=primary_model,
                subject=self.subject,
            )
            hit = self.cache.get(cache_key)
            if hit is not None:
                yield {
                    "event": "sources",
                    "sources": hit["sources"],
                    "class_filter": hit["class_filter"],
                    "cached": True,
                }
                yield {"event": "token", "text": hit["answer"]}
                yield {
                    "event": "done",
                    "model_used": hit["model_used"],
                    "tutor_mode": hit["tutor_mode"],
                    "cached": True,
                }
                return

        retrieval_query = self._search_query_with_history(question, history)
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=retrieval_query,
            class_num=class_num,
            class_mode=class_mode,
            top_k=k,
            include_answers=include_answers,
        )
        sources_dicts = [asdict(ch) for ch in chunks]
        yield {
            "event": "sources",
            "sources": sources_dicts,
            "class_filter": class_num,
            "cached": False,
        }

        if not chunks:
            msg = "No matching excerpts were found in the indexed NCERT Mathematics books for that filter."
            yield {"event": "token", "text": msg}
            yield {"event": "done", "model_used": primary_model, "tutor_mode": tutor_mode, "cached": False}
            return

        messages = self._build_messages(
            question=question,
            chunks=chunks,
            class_num=class_num,
            cross_class_note=cross_class_note,
            tutor_mode=tutor_mode,
            history=history,
        )

        supports_stream = hasattr(self.completer, "stream")
        last_err: Exception | None = None
        chosen_model = primary_model
        full_answer = ""

        for candidate in candidates:
            emitted: list[str] = []
            try:
                if supports_stream:
                    for token in self.completer.stream(
                        messages=messages,
                        model=candidate,
                        temperature=temperature,
                    ):
                        emitted.append(token)
                        yield {"event": "token", "text": token}
                    full_answer = "".join(emitted).strip()
                    if len(full_answer) < 100 and not emitted:
                        raise RuntimeError(f"Model {candidate} returned empty stream.")
                else:
                    full_answer = self.completer.complete(
                        messages=messages,
                        model=candidate,
                        temperature=temperature,
                    )
                    yield {"event": "token", "text": full_answer}
                chosen_model = candidate
                break
            except Exception as exc:
                last_err = exc
                # Only retry if nothing was streamed yet and error is retryable
                if emitted or not _is_retryable_error(exc):
                    raise
        else:
            if last_err is not None:
                raise last_err

        if can_cache and len(full_answer) >= 100:
            self.cache.set(
                cache_key=cache_key,
                question=question,
                answer=full_answer,
                sources=sources_dicts,
                model_used=chosen_model,
                class_filter=class_num,
                tutor_mode=tutor_mode,
            )

        yield {
            "event": "done",
            "model_used": chosen_model,
            "tutor_mode": tutor_mode,
            "cached": False,
        }

    def generate_quiz(
        self,
        topic: str,
        class_num: int | None = None,
        class_mode: str = "exact",
        num_questions: int = 5,
        top_k: int = 6,
        model: str | None = None,
        include_answers: bool = True,
    ) -> dict:
        """Retrieve textbook context and generate a structured MCQ exam payload."""
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=topic,
            class_num=class_num,
            class_mode=class_mode,
            top_k=top_k,
            include_answers=include_answers,
        )
        if not chunks:
            raise ValueError("No matching NCERT excerpts were found for that quiz topic.")

        context_text = format_context(chunks, max_chunks=4, max_chars=950)
        class_hint = f"Target Level: Class {class_num}" if class_num else "Target Level: Classes 1-12"
        quiz_prompt = (
            f"Create exactly {num_questions} conceptual and numerical MCQ questions grounded strictly in these excerpts.\n"
            "Respond ONLY with valid JSON (no prose before or after) matching this exact schema:\n"
            '{"questions":[{"question":"...","options":["opt A","opt B","opt C","opt D"],'
            '"correct_index":0,"explanation":"1-sentence NCERT explanation","citation":"[Class X | Chapter | Page Y]"}]}\n'
            "Use `$...$` for LaTeX math inside strings and properly escape backslashes (`\\\\`) in JSON."
        )
        messages = [
            {"role": "system", "content": BASE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"{class_hint}{cross_class_note}\n\nExcerpts:\n{context_text}\n\nTopic: {topic}\n\n{quiz_prompt}",
            },
        ]

        candidates = self._candidate_models(model)
        last_err: Exception | None = None
        questions: list[dict] = []
        chosen_model = candidates[0]

        for candidate in candidates:
            try:
                raw = self.completer.complete(messages=messages, model=candidate, temperature=0.2)
                questions = parse_quiz_json(raw)
                if not questions:
                    raise ValueError(f"Model {candidate} returned zero parseable quiz questions.")
                chosen_model = candidate
                break
            except Exception as exc:
                last_err = exc
                if not (_is_retryable_error(exc) or isinstance(exc, (ValueError, json.JSONDecodeError))):
                    raise
        else:
            if last_err is not None:
                raise last_err

        return {
            "subject": self.subject,
            "topic": topic,
            "model_used": chosen_model,
            "questions": questions[:num_questions],
            "sources": [asdict(ch) for ch in chunks],
        }
