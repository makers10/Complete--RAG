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
        "Structure your response like a clear, warm Indian NCERT teacher writing for a real student:\n"
        "1. **Easy Intuition:** Start with 2–3 crystal-clear everyday sentences (e.g., apples, marbles, books, steps on a number line, or ₹) explaining what the concept means and why it works.\n"
        "2. **Core Idea & NCERT Rule / Formula:** Explain the rule or definition in plain language first, and write symbolic LaTeX formulas (`$...$`, `$$...$$`) ONLY when they are mathematically accurate and genuinely helpful (never write tautologies like $a+b=a+b$ or forced algebraic symbols for basic arithmetic).\n"
        "3. **Step-by-Step Worked Example:** Walk through one concrete, easy-to-follow example with verified arithmetic.\n"
        "4. **Citations:** Cite only the `[Class X | Chapter Title | Page Y]` excerpts you actually used."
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
    "research": (
        "Perform a thorough **Multi-Chapter Deep NCERT Research Brief** using ALL provided textbook excerpts:\n"
        "1. **Core Concept & Intuition:** Explain why this idea exists and how it works conceptually.\n"
        "2. **Exact Definitions, Formulas & Proofs:** Give rigorous NCERT statements and derivations in LaTeX (`$...$`, `$$...$$`).\n"
        "3. **Cross-Class Curriculum Progression:** Highlight how foundational chapters and higher classes connect inside the excerpts.\n"
        "4. **Exam Edge Cases, Common Mistakes & Worked Examples:** Walk through key variations tested in CBSE exams.\n"
        "5. **Full Page Citations:** List every `[Class X | Chapter Title | Page Y]` used."
    ),
}

LANGUAGE_INSTRUCTIONS = {
    "english": "Explain clearly in natural, student-friendly English.",
    "hinglish": (
        "Explain warmly in everyday Hinglish (natural mix of Roman-script Hindi + English words like "
        "'Dekho', 'Iska matlab hai', 'Ab step 2 mein'), while keeping all technical NCERT terms and LaTeX formulas exact."
    ),
    "hindi": (
        "Explain clearly in simple Hindi using Devanagari script (हिंदी), while keeping NCERT symbols and LaTeX math formulas (`$...$`, `$$...$$`) exact."
    ),
}

BASE_SYSTEM_PROMPT = """You are a friendly, expert NCERT & Study Tutor for Classes 1 to 12 in India.
Answer the student's question accurately using the provided textbook/notes excerpts and prior conversation context.

Rules:
- Ground definitions, statements, formulas, and examples in the provided excerpts, and ensure EVERY mathematical statement and calculation is 100% mathematically true.
- Never write tautologies (like $a + b = a + b$), never invent fake rule labels (like "see rule c, d, e") unless directly quoted, and never write broken sign formulas (when signs differ, subtract the smaller magnitude from the larger magnitude and keep the sign of the number with the larger magnitude).
- Use natural everyday Indian NCERT examples (marbles, apples, books, floor steps, ₹) rather than foreign currency.
- Match the student's grade level using simple school notation (avoid university/advanced symbols like `\\operatorname{sgn}` for basic topics).
- If a student asks a broad foundational topic (like "Addition" or "Subtraction") with no class filter, explain the basic whole-number meaning first before briefly noting how higher classes extend it (e.g. integers) if present in the excerpts.
- Use ONLY paired LaTeX delimiters: `$...$` for inline math and `$$...$$` on its own line for display math. NEVER use `\\[...\\]` or mix `$$` with `\\]`.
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
            timeout=25.0,
            max_retries=0,
            default_headers={
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "NCERT Multi-Subject RAG",
            },
        )
        self.last_finish_reason: str = "stop"

    def complete(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        response = self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=3200,
        )
        self.last_finish_reason = str(response.choices[0].finish_reason or "stop")
        content = (response.choices[0].message.content or "").strip()
        if len(content) < 100:
            raise RuntimeError(
                f"Model {model} returned empty/incomplete content (len={len(content)}, finish_reason={self.last_finish_reason})."
            )
        return content

    def stream(self, messages: list[dict[str, str]], model: str, temperature: float) -> Iterator[str]:
        self.last_finish_reason = "stop"
        response = self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=3200,
            stream=True,
        )
        for chunk in response:
            if not chunk.choices:
                continue
            if getattr(chunk.choices[0], "finish_reason", None):
                self.last_finish_reason = str(chunk.choices[0].finish_reason)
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


def _load_llm_json(raw_text: str) -> dict | list:
    """Extract and parse JSON from an LLM output, repairing fences and raw LaTeX backslashes."""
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
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        repaired = re.sub(r'\\(?!["\\/nru]|(?:t|f|b)(?![a-zA-Z]))', r"\\\\", cleaned)
        return json.loads(repaired, strict=False)


def parse_quiz_json(raw_text: str) -> list[dict]:
    """Parse structured MCQ list from an LLM response."""
    data = _load_llm_json(raw_text)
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
        language: str = "english",
    ) -> list[dict[str, str]]:
        mode_guide = TUTOR_MODE_INSTRUCTIONS.get(tutor_mode, TUTOR_MODE_INSTRUCTIONS["simple"])
        lang_guide = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["english"])
        system_content = (
            f"{BASE_SYSTEM_PROMPT}\nSubject Focus: {self.subject.title()}\n"
            f"Language Requirement: {lang_guide}\n\n{mode_guide}"
        )
        messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]

        if history:
            for msg in history[-6:]:
                role = msg.get("role", "")
                content = (msg.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:800]})

        class_hint = f"Target Level: Class {class_num}" if class_num else "Target Level: Classes 1-12"
        max_ctx_chunks = 8 if tutor_mode == "research" else 4
        context_text = format_context(chunks, max_chunks=max_ctx_chunks)
        user_message = (
            f"{class_hint}{cross_class_note}\n\n"
            f"NCERT Textbook Excerpts:\n{context_text}\n\n"
            f"Student Question: {question}"
        )
        messages.append({"role": "user", "content": user_message})
        return messages

    @staticmethod
    def _is_followup_question(question: str, history: list[dict[str, str]] | None) -> bool:
        """Detect whether a question actually depends on prior conversation turns."""
        if not history:
            return False
        norm_q = " ".join(question.lower().split())
        prior_users = {
            " ".join(str(m.get("content") or "").lower().split())
            for m in history
            if m.get("role") == "user"
        }
        # Exact repeat of a prior query should behave deterministically & use cache
        if norm_q in prior_users:
            return False
        if re.search(
            r"\b(step|above|that|this|it|they|them|those|these|previous|more|again|simpler|easier|another|why|how|elaborate|shorten|continue|next|verify)\b",
            norm_q,
        ):
            return True
        if re.match(r"^(and|but|so|also|then|what about|can you|please|explain it)\b", norm_q):
            return True
        return norm_q in {"why?", "how?", "more?", "again?", "example?", "proof?"}

    def _search_query_with_history(self, question: str, history: list[dict[str, str]] | None) -> str:
        """Augment true follow-up questions with the last user topic for accurate retrieval."""
        if not self._is_followup_question(question, history):
            return question
        last_user = next((m.get("content", "") for m in reversed(history or []) if m.get("role") == "user"), "")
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
        temperature: float = 0.0,
        tutor_mode: str = "simple",
        history: list[dict[str, str]] | None = None,
        use_cache: bool = True,
        language: str = "english",
    ) -> RAGResponse:
        k = top_k or self.settings.top_k
        candidates = self._candidate_models(model)
        primary_model = candidates[0]
        is_followup = self._is_followup_question(question, history)
        can_cache = use_cache and not is_followup
        effective_history = history if is_followup else None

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
                language=language,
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

        retrieval_query = self._search_query_with_history(question, effective_history)
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=retrieval_query,
            class_num=class_num,
            class_mode=class_mode,
            top_k=k,
            include_answers=include_answers,
        )

        if not chunks:
            return RAGResponse(
                answer=f"No matching excerpts were found in the indexed {self.subject.title()} material for that filter.",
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
            history=effective_history,
            language=language,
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
        was_truncated = getattr(self.completer, "last_finish_reason", "stop") == "length"
        if can_cache and len(answer) >= 100 and not was_truncated:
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
        temperature: float = 0.0,
        tutor_mode: str = "simple",
        history: list[dict[str, str]] | None = None,
        use_cache: bool = True,
        language: str = "english",
    ) -> Iterator[dict]:
        """Yield `sources` immediately (~57ms), then stream `token` chunks, then `done`."""
        k = top_k or self.settings.top_k
        candidates = self._candidate_models(model)
        primary_model = candidates[0]
        is_followup = self._is_followup_question(question, history)
        can_cache = use_cache and not is_followup
        effective_history = history if is_followup else None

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
                language=language,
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

        retrieval_query = self._search_query_with_history(question, effective_history)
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
            msg = f"No matching excerpts were found in the indexed {self.subject.title()} material for that filter."
            yield {"event": "token", "text": msg}
            yield {"event": "done", "model_used": primary_model, "tutor_mode": tutor_mode, "cached": False}
            return

        messages = self._build_messages(
            question=question,
            chunks=chunks,
            class_num=class_num,
            cross_class_note=cross_class_note,
            tutor_mode=tutor_mode,
            history=effective_history,
            language=language,
        )

        supports_stream = hasattr(self.completer, "stream")
        last_err: Exception | None = None
        chosen_model = primary_model
        full_answer = ""

        for candidate in candidates:
            emitted: list[str] = []
            buffered: list[str] = []
            flushed_stream = False
            try:
                if supports_stream:
                    for token in self.completer.stream(
                        messages=messages,
                        model=candidate,
                        temperature=temperature,
                    ):
                        emitted.append(token)
                        if not flushed_stream:
                            buffered.append(token)
                            if sum(len(x) for x in buffered) >= 40:
                                flushed_stream = True
                                yield {"event": "token", "text": "".join(buffered)}
                                buffered.clear()
                        else:
                            yield {"event": "token", "text": token}
                    if buffered:
                        flushed_stream = True
                        yield {"event": "token", "text": "".join(buffered)}
                        buffered.clear()
                    full_answer = "".join(emitted).strip()
                    if len(full_answer) < 40:
                        raise RuntimeError(f"Model {candidate} returned empty/short stream.")
                else:
                    full_answer = self.completer.complete(
                        messages=messages,
                        model=candidate,
                        temperature=temperature,
                    )
                    flushed_stream = True
                    yield {"event": "token", "text": full_answer}
                chosen_model = candidate
                break
            except Exception as exc:
                last_err = exc
                # Retry on backup models unless substantial tokens already reached client or error is fatal
                if flushed_stream or not _is_retryable_error(exc):
                    raise
        else:
            if last_err is not None:
                raise last_err

        was_truncated = getattr(self.completer, "last_finish_reason", "stop") == "length"
        if can_cache and len(full_answer) >= 100 and not was_truncated:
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

    def _complete_json_with_fallback(
        self,
        messages: list[dict[str, str]],
        model: str | None,
        validator,
    ) -> tuple[dict | list, str]:
        candidates = self._candidate_models(model)
        last_err: Exception | None = None
        for candidate in candidates:
            try:
                raw = self.completer.complete(messages=messages, model=candidate, temperature=0.2)
                parsed = validator(raw)
                return parsed, candidate
            except Exception as exc:
                last_err = exc
                if not (_is_retryable_error(exc) or isinstance(exc, (ValueError, json.JSONDecodeError))):
                    raise
        if last_err is not None:
            raise last_err
        raise RuntimeError("No candidate models available.")

    def generate_quiz(
        self,
        topic: str,
        class_num: int | None = None,
        class_mode: str = "exact",
        num_questions: int = 5,
        top_k: int = 6,
        model: str | None = None,
        include_answers: bool = True,
        language: str = "english",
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
        lang_guide = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["english"])
        quiz_prompt = (
            f"Create exactly {num_questions} conceptual and numerical MCQ questions grounded strictly in these excerpts.\n"
            f"Language: {lang_guide}\n"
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

        def _validate_quiz(raw: str) -> list[dict]:
            items = parse_quiz_json(raw)
            if not items:
                raise ValueError("Model returned zero parseable quiz questions.")
            return items

        questions, chosen_model = self._complete_json_with_fallback(messages, model, _validate_quiz)
        return {
            "subject": self.subject,
            "topic": topic,
            "model_used": chosen_model,
            "questions": questions[:num_questions],
            "sources": [asdict(ch) for ch in chunks],
        }

    def grade_answer_sheet(
        self,
        student_work: str,
        question: str = "",
        max_marks: int = 4,
        class_num: int | None = None,
        class_mode: str = "exact",
        top_k: int = 6,
        model: str | None = None,
        language: str = "english",
    ) -> dict:
        """Grade a student's extracted solution step-by-step against NCERT marking standards."""
        search_query = f"{question} {student_work}".strip()[:400]
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=search_query,
            class_num=class_num,
            class_mode=class_mode,
            top_k=top_k,
            include_answers=True,
        )
        context_text = format_context(chunks, max_chunks=4, max_chars=900) if chunks else "No matching excerpts."
        lang_guide = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["english"])
        grade_prompt = (
            f"Act as a strict but helpful CBSE Board Examiner grading a {max_marks}-mark answer.\n"
            f"Language: {lang_guide}\n"
            "Evaluate the student's steps using NCERT marking rules (step marks for given/formula, substitution, final value & units).\n"
            "Respond ONLY with valid JSON matching this schema:\n"
            f'{{"awarded_marks": 2.5, "max_marks": {max_marks}, "verdict": "Partially Correct", '
            '"steps_correct": ["..."], "marks_deducted": ["(-1 mark) ..."], '
            '"examiner_tip": "...", "model_answer": "Full step-by-step LaTeX NCERT solution"}}'
        )
        q_line = f"Original Question: {question}\n" if question.strip() else ""
        messages = [
            {"role": "system", "content": BASE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"{q_line}Maximum Marks: {max_marks}{cross_class_note}\n\n"
                    f"Student's Transcribed Solution:\n{student_work}\n\n"
                    f"NCERT Reference Excerpts:\n{context_text}\n\n{grade_prompt}"
                ),
            },
        ]

        def _validate_grade(raw: str) -> dict:
            data = _load_llm_json(raw)
            if not isinstance(data, dict) or "awarded_marks" not in data:
                raise ValueError("Invalid grader JSON schema.")
            awarded = max(0.0, min(float(max_marks), float(data.get("awarded_marks", 0))))
            return {
                "awarded_marks": round(awarded, 2),
                "max_marks": int(max_marks),
                "verdict": str(data.get("verdict") or "Evaluated"),
                "steps_correct": [str(s) for s in (data.get("steps_correct") or [])],
                "marks_deducted": [str(s) for s in (data.get("marks_deducted") or [])],
                "examiner_tip": str(data.get("examiner_tip") or ""),
                "model_answer": str(data.get("model_answer") or ""),
            }

        graded, chosen_model = self._complete_json_with_fallback(messages, model, _validate_grade)
        return {
            **graded,
            "subject": self.subject,
            "extracted_work": student_work,
            "model_used": chosen_model,
            "sources": [asdict(ch) for ch in chunks],
        }

    def generate_worksheet(
        self,
        topics: str,
        class_num: int | None = None,
        num_mcq: int = 4,
        num_short: int = 3,
        num_long: int = 2,
        difficulty: str = "board",
        top_k: int = 8,
        model: str | None = None,
        language: str = "english",
    ) -> dict:
        """Generate a structured printable Question Paper + Step-by-Step Teacher Solution Key."""
        chunks, cross_class_note = self._retrieve_with_fallback(
            question=topics,
            class_num=class_num,
            class_mode="exact",
            top_k=top_k,
            include_answers=True,
        )
        if not chunks:
            raise ValueError("No matching NCERT excerpts were found for those worksheet chapters/topics.")

        context_text = format_context(chunks, max_chunks=5, max_chars=850)
        total_qs = num_mcq + num_short + num_long
        lang_guide = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["english"])
        ws_prompt = (
            f"Create an NCERT exam worksheet on [{topics}] ({difficulty} difficulty) with exactly {total_qs} questions:\n"
            f"- {num_mcq} MCQs (Section A, 1 mark each, with 4 options)\n"
            f"- {num_short} Short Answer questions (Section B, 2-3 marks each)\n"
            f"- {num_long} Long Answer / Case questions (Section C, 4-5 marks each)\n"
            f"Language: {lang_guide}\n"
            "Respond ONLY with valid JSON matching this schema:\n"
            '{"title":"...","questions":[{"section":"Section A (MCQ)","marks":1,'
            '"question":"...","options":["...","...","...","..."],"answer":"Step-by-step answer","citation":"Class X | Ch | p.Y"}]}'
        )
        class_hint = f"Class {class_num}" if class_num else "Classes 1-12"
        messages = [
            {"role": "system", "content": BASE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Level: {class_hint}{cross_class_note}\n\nNCERT Excerpts:\n{context_text}\n\n{ws_prompt}",
            },
        ]

        def _validate_ws(raw: str) -> dict:
            data = _load_llm_json(raw)
            raw_qs = data.get("questions", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            if not raw_qs:
                raise ValueError("Model returned zero worksheet questions.")
            qs: list[dict] = []
            max_marks = 0
            for item in raw_qs:
                if not isinstance(item, dict) or not str(item.get("question") or "").strip():
                    continue
                marks = max(1, min(6, int(item.get("marks") or 1)))
                max_marks += marks
                qs.append(
                    {
                        "section": str(item.get("section") or "Section"),
                        "marks": marks,
                        "question": str(item.get("question") or "").strip(),
                        "options": [str(o) for o in (item.get("options") or [])][:4],
                        "answer": str(item.get("answer") or "").strip(),
                        "citation": str(item.get("citation") or "").strip(),
                    }
                )
            if not qs:
                raise ValueError("No valid worksheet questions parsed.")
            return {
                "title": str((data.get("title") if isinstance(data, dict) else None) or f"NCERT Worksheet: {topics}"),
                "max_marks": max_marks,
                "questions": qs,
            }

        ws, chosen_model = self._complete_json_with_fallback(messages, model, _validate_ws)
        return {
            **ws,
            "subject": self.subject,
            "model_used": chosen_model,
            "sources": [asdict(ch) for ch in chunks],
        }
