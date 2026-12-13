"""Automated tests for NCERT Maths RAG pipeline, cache eviction, streaming, and FastAPI."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Iterator, Sequence

import numpy as np
from fastapi.testclient import TestClient

import app as web_app
from eval.run_eval import evaluate_retrieval
from src.cache import AnswerCache
from src.chunker import build_chunks
from src.config import Settings
from src.indexer import build_hybrid_index
from src.ingest import PageRecord, clean_page_text, dedupe_faux_bold, extract_pdf_pages, normalize_math_glyphs, parse_ncert_filename
from src.ocr_vision import DiagramCache, LocalRapidOCR, enrich_page_text
from src.rag import MathsRAGPipeline
from src.retriever import HybridRetriever, clean_chapter_title, normalize_math_query
from src.subject_store import SubjectStore


class HashEmbedder:
    """Fast deterministic local embedder for unit tests (no model download needed)."""

    def __init__(self, dim: int = 32) -> None:
        self.dim = dim

    def encode(self, texts: Sequence[str], batch_size: int = 64) -> np.ndarray:
        vecs = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for tok in text.lower().split():
                idx = hash(tok) % self.dim
                vecs[row, idx] += 1.0
            norm = np.linalg.norm(vecs[row])
            if norm > 0:
                vecs[row] /= norm
        return vecs


class FakeCompleter:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        self.calls += 1
        user_msg = messages[-1]["content"]
        assert "NCERT Textbook Excerpts" in user_msg
        return (
            "Pythagoras theorem states $a^2 + b^2 = c^2$ in a right triangle. "
            "This is a foundational result in geometry [Class 10 | Chapter 6: Triangles | Page 12]."
        )

    def stream(self, messages: list[dict[str, str]], model: str, temperature: float) -> Iterator[str]:
        self.calls += 1
        for tok in ["Pythagoras theorem ", "states $a^2 + b^2 = c^2$ ", "with clear geometry steps and [Class 10 | Chapter 6: Triangles | Page 12]."]:
            yield tok


def test_parse_ncert_filename_classes_1_to_12():
    m1 = parse_ncert_filename(Path("aejm101.pdf"))
    assert m1.class_num == 1 and m1.chapter_num == 1 and m1.doc_type == "chapter"

    m7 = parse_ncert_filename(Path("gegp205.pdf"))
    assert m7.class_num == 7 and m7.part == 2 and m7.chapter_num == 5 and m7.doc_type == "chapter"

    m10_ans = parse_ncert_filename(Path("jemh1an.pdf"))
    assert m10_ans.class_num == 10 and m10_ans.doc_type == "answers"

    m12_ps = parse_ncert_filename(Path("lemh2ps.pdf"))
    assert m12_ps.class_num == 12 and m12_ps.part == 2 and m12_ps.doc_type == "prelims"


def test_clean_page_text_and_query_normalization():
    raw = "Reprint 2025-26\nMATHEMATICS\n23\nLet x^2 + 5x + 6 = 0.\nRationalised 2023-24\n"
    cleaned = clean_page_text(raw)
    assert "Reprint" not in cleaned
    assert "Rationalised" not in cleaned
    assert "x^2 + 5x + 6 = 0" in cleaned
    assert clean_chapter_title("Chapter 6: TRIANGLES 73") == "Chapter 6: Triangles"
    assert clean_chapter_title("Chapter 7: PROBABILITY", class_num=12, part=2, chapter_num=7) == "Chapter 13: Probability"
    assert clean_chapter_title("Chapter 1: LARGE NUMBERS1", class_num=7, part=1, chapter_num=1) == "Chapter 1: Large Numbers"
    assert clean_chapter_title("Chapter 1: GEOMETRIC1", class_num=7, part=2, chapter_num=1) == "Part 2 • Chapter 1: Geometric"
    assert "Exercise 8.3" in normalize_math_query("Solve Ex 8.3 Q4")
    glyphs = "In \uf044ABC, 3 \uf02b 2 = 5, \uf03d, \uf071, \uf0d0ABC, \uf0e6x\uf0f6"
    normed = normalize_math_glyphs(glyphs)
    assert "ΔABC" in normed and "3 + 2 = 5" in normed and "θ" in normed and "∠ABC" in normed and "(x)" in normed
    assert dedupe_faux_bold("LetLet usus Play—Play— AdditionAddition withwith didi and mama") == "Let us Play— Addition with didi and mama"
    assert clean_chapter_title("Chapter 4: ChapterChapter We the") == "Chapter 4: We the"
    assert clean_chapter_title("Chapter 12: GiveGive andand TakeTake1212") == "Chapter 12: Give and Take"


def test_cache_lru_eviction_and_ttl(tmp_path: Path):
    cache = AnswerCache(tmp_path / "cache.db", max_entries=2, ttl_seconds=2)
    cache.set("k1", "q1", "a1", [], "m", None, "simple")
    time.sleep(0.02)
    cache.set("k2", "q2", "a2", [], "m", None, "simple")
    # Access k1 so k2 becomes least-recently-used
    assert cache.get("k1") is not None
    time.sleep(0.02)
    cache.set("k3", "q3", "a3", [], "m", None, "simple")

    stats = cache.stats()
    assert stats.entries == 2
    assert cache.get("k2") is None  # LRU evicted
    assert cache.get("k1") is not None
    assert cache.get("k3") is not None

    # Test TTL expiration
    time.sleep(2.1)
    assert cache.get("k1") is None


def test_stitching_rag_cache_streaming_and_api(tmp_path: Path):
    pdf_file = tmp_path / "jemh106.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n%test\n")

    pages = [
        PageRecord(
            doc_id="c10_p1_jemh106_pg7",
            file_path=str(pdf_file),
            file_name="jemh106.pdf",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=6,
            chapter_title="Chapter 6: TRIANGLES 73",
            page_num=7,
            text="This is due to the following theorem (known as the Basic Proportionality Theorem):",
        ),
        PageRecord(
            doc_id="c10_p1_jemh106_pg8",
            file_path=str(pdf_file),
            file_name="jemh106.pdf",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=6,
            chapter_title="Chapter 6: TRIANGLES 73",
            page_num=8,
            text="Theorem 6.1: If a line is drawn parallel to one side of a triangle to intersect the other two sides...",
        ),
    ]

    data_dir = tmp_path / "data"
    index_dir = tmp_path / "index"
    chunks = build_chunks(pages, output_dir=data_dir)
    embedder = HashEmbedder()
    build_hybrid_index(chunks, index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder)

    retriever = HybridRetriever(index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder)
    hits = retriever.retrieve("Basic Proportionality Theorem", top_k=2, class_num=10)
    assert hits[0].chapter_title == "Chapter 6: Triangles"
    assert "Continued on Page 8" in hits[0].text or "Theorem 6.1" in hits[0].text

    class BoostSecondReranker:
        def score(self, query: str, passages: Sequence[str]) -> list[float]:
            return [0.1 if i == 0 else 0.99 for i in range(len(passages))]

    reranked_ret = HybridRetriever(
        index_dir=index_dir,
        embedding_model_name="hash-test",
        embedder=embedder,
        reranker=BoostSecondReranker(),
    )
    rr_hits = reranked_ret.retrieve("Basic Proportionality Theorem", top_k=2, class_num=10)
    assert rr_hits[0].page_num == 8

    completer = FakeCompleter()
    settings = Settings(
        openrouter_api_key="test-key",
        openrouter_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        ncert_data_dir=tmp_path,
        embedding_model="hash-test",
        index_dir=index_dir,
        processed_dir=data_dir,
        top_k=3,
        cache_db_path=data_dir / "answer_cache.db",
    )
    rag = MathsRAGPipeline(settings=settings, retriever=retriever, completer=completer)

    # First call hits completer, second hits cache
    res1 = rag.ask("Basic Proportionality Theorem", class_num=10, tutor_mode="hint")
    assert not res1.cached and completer.calls == 1
    res2 = rag.ask("Basic Proportionality Theorem", class_num=10, tutor_mode="hint")
    assert res2.cached and completer.calls == 1

    # Repeating identical standalone query even when chatHistory is present STILL returns cached answer
    res_repeat = rag.ask(
        "Basic Proportionality Theorem",
        class_num=10,
        tutor_mode="hint",
        history=[{"role": "user", "content": "Basic Proportionality Theorem"}, {"role": "assistant", "content": res1.answer}],
    )
    assert res_repeat.cached and res_repeat.answer == res1.answer

    # True multi-turn follow-up bypasses single-turn cache
    res3 = rag.ask(
        "Give a simpler step",
        class_num=10,
        tutor_mode="simple",
        history=[{"role": "user", "content": "Basic Proportionality Theorem"}],
    )
    assert not res3.cached and completer.calls == 2

    # Wire FastAPI state
    web_app.state.settings = settings
    web_app.state.retriever = retriever
    web_app.state.rag = rag
    web_app.state.pdf_map = {"jemh106.pdf": pdf_file}

    client = TestClient(web_app.app)
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json()["cache"]["entries"] >= 1
    assert client.get("/api/cache/stats").status_code == 200
    assert client.get("/api/pdf/jemh106.pdf").status_code == 200
    assert client.get("/api/pdf/..%2Fsecret.pdf").status_code in {400, 404}
    arch_pdf = client.get("/api/architecture-pdf")
    assert arch_pdf.status_code == 200
    assert "attachment" in arch_pdf.headers.get("content-disposition", "")
    assert arch_pdf.content.startswith(b"%PDF-")

    stream_res = client.post(
        "/api/ask/stream",
        json={"question": "Basic Proportionality Theorem", "class_num": 10, "tutor_mode": "quiz"},
    )
    assert stream_res.status_code == 200
    assert '"event": "sources"' in stream_res.text
    assert '"event": "done"' in stream_res.text

    export_res = client.post(
        "/api/export-pdf",
        json={"title": "My Notes", "items": [{"question": "Q1", "answer": "A1", "meta": "Class 10"}]},
    )
    assert export_res.status_code == 200
    assert export_res.content.startswith(b"%PDF-")

    # Multi-subject upload + query test
    store = SubjectStore(
        settings=Settings(
            openrouter_api_key="test-key",
            openrouter_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            openrouter_base_url="https://openrouter.ai/api/v1",
            ncert_data_dir=tmp_path,
            embedding_model="hash-test",
            index_dir=index_dir,
            processed_dir=data_dir,
            top_k=3,
            cache_db_path=data_dir / "answer_cache.db",
            indexes_dir=tmp_path / "indexes",
            uploads_dir=tmp_path / "uploads",
        ),
        embedder=embedder,
        completer=completer,
    )
    web_app.state.store = store
    up = client.post(
        "/api/upload",
        data={"subject": "science", "class_num": "8"},
        files={"files": ("photosynthesis.txt", b"Photosynthesis is the process by which green plants make food using sunlight and chlorophyll.")},
    )
    assert up.status_code == 200 and up.json()["total_chunks"] >= 1
    assert client.get("/api/subjects").json()["subjects"]["science"]["ready"] is True
    sci_ret = client.post("/api/retrieve", json={"query": "chlorophyll photosynthesis", "subject": "science"})
    assert sci_ret.status_code == 200 and sci_ret.json()["count"] >= 1

    assert client.delete("/api/cache").status_code == 200


def test_eval_dataset_and_runner(tmp_path: Path):
    import json

    dataset_path = Path(__file__).resolve().parent.parent / "eval" / "golden_questions.json"
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(cases) >= 35
    covered_classes = {c["expected_class"] for c in cases}
    assert covered_classes == set(range(1, 13))

    pages = [
        PageRecord(
            doc_id="c10_p1_jemh106_pg7",
            file_path="jemh106.pdf",
            file_name="jemh106.pdf",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=6,
            chapter_title="Chapter 6: Triangles",
            page_num=7,
            text="Basic Proportionality Theorem Theorem 6.1 parallel side triangle.",
        )
    ]
    data_dir = tmp_path / "data"
    index_dir = tmp_path / "index"
    chunks = build_chunks(pages, output_dir=data_dir)
    embedder = HashEmbedder()
    build_hybrid_index(chunks, index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder)
    retriever = HybridRetriever(index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder)

    metrics = evaluate_retrieval(
        retriever,
        [{"id": "t1", "query": "Basic Proportionality Theorem", "class_filter": 10, "expected_class": 10, "expected_chapter": 6, "keywords": ["proportionality"]}],
        top_k=3,
    )
    assert metrics["chapter_hit_rate"] == 1.0
    assert metrics["keyword_hit_rate"] == 1.0
    assert metrics["mrr"] == 1.0


def test_ocr_and_vision_enrichment_and_cache(tmp_path: Path):
    import io
    import pymupdf
    from PIL import Image, ImageDraw

    cache = DiagramCache(tmp_path / "diagram_cache.json")

    class FakeOCR:
        def __init__(self):
            self.calls = 0

        def extract_text(self, png_bytes: bytes) -> str:
            self.calls += 1
            return "Scanned text: Triangle ABC has angle 90 degrees."

    class FakeVision:
        def __init__(self):
            self.calls = 0

        def describe_image(self, png_bytes: bytes) -> str:
            self.calls += 1
            return "Right-angled triangle ABC with hypotenuse AC."

    ocr = FakeOCR()
    vision = FakeVision()

    enriched = enrich_page_text(
        file_name="scan.pdf",
        page_num=1,
        cleaned_text="",
        image_count=1,
        render_png_fn=lambda dpi: b"fake-png",
        ocr_provider=ocr,
        vision_provider=vision,
        cache=cache,
        enable_ocr=True,
        enable_vision=True,
    )
    assert "Triangle ABC" in enriched
    assert "[Figure Description]" in enriched
    assert ocr.calls == 1 and vision.calls == 1

    # Second call hits DiagramCache without calling providers again
    enriched2 = enrich_page_text(
        file_name="scan.pdf",
        page_num=1,
        cleaned_text="",
        image_count=1,
        render_png_fn=lambda dpi: b"fake-png",
        ocr_provider=ocr,
        vision_provider=vision,
        cache=cache,
        enable_ocr=True,
        enable_vision=True,
    )
    assert enriched2 == enriched
    assert ocr.calls == 1 and vision.calls == 1
    cache.save()
    assert (tmp_path / "diagram_cache.json").exists()

    # Real LocalRapidOCR smoke test on an image-only PDF page
    img = Image.new("RGB", (500, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.text((25, 40), "NCERT MATHS TEST 2026", fill="black")
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")

    scanned_pdf = tmp_path / "scanned_image_only.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=120)
    page.insert_image(page.rect, stream=img_buf.getvalue())
    doc.save(str(scanned_pdf))
    doc.close()

    extracted = extract_pdf_pages(
        scanned_pdf,
        ocr_provider=LocalRapidOCR(),
        enable_ocr=True,
        enable_vision=False,
    )
    assert len(extracted) == 1
    assert "NCERT" in extracted[0].upper() or "2026" in extracted[0]


def test_interactive_quiz_and_ocr_image_endpoints(tmp_path: Path):
    import io
    import json
    from fastapi.testclient import TestClient
    from PIL import Image, ImageDraw
    import app as web_app
    from src.config import Settings
    from src.ocr_vision import LocalRapidOCR, extract_question_from_image
    from src.rag import MathsRAGPipeline, parse_quiz_json
    from src.retriever import HybridRetriever
    from src.chunker import ChunkRecord
    from src.indexer import build_hybrid_index

    # 1. Verify resilient LaTeX-in-JSON quiz parser
    raw_llm_quiz = r"""```json
    {
      "questions": [
        {
          "question": "What is $\sqrt{16} + \frac{1}{2}$?",
          "options": ["0", "4.5", "2", "\pi"],
          "correct_index": 1,
          "explanation": "Equals $4 + 0.5 = 4.5$ ($\sqrt{16} = 4$).",
          "citation": "[Class 8 | Squares | Page 1]"
        }
      ]
    }
    ```"""
    parsed = parse_quiz_json(raw_llm_quiz)
    assert len(parsed) == 1
    assert parsed[0]["correct_index"] == 1
    assert parsed[0]["options"][1] == "4.5"
    assert r"\frac" in parsed[0]["question"]

    # 2. Verify POST /api/quiz endpoint with fake structured completer
    class FakeQuizCompleter:
        def complete(self, messages, model, temperature):
            return json.dumps(
                {
                    "questions": [
                        {
                            "question": f"Sample Q{i} on Quadratic Formula",
                            "options": ["Option A", "Option B", "Option C", "Option D"],
                            "correct_index": i % 4,
                            "explanation": "Derived from discriminant.",
                            "citation": "[Class 10 | Quadratic Equations | Page 5]",
                        }
                        for i in range(1, 6)
                    ]
                }
            )

    embedder = HashEmbedder()
    chunks = [
        ChunkRecord(
            chunk_id="q1",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=4,
            chapter_title="Chapter 4: Quadratic Equations",
            page_num=5,
            file_name="jemh104.pdf",
            section_type="concept",
            text="Quadratic formula: x = (-b +/- sqrt(b^2 - 4ac)) / 2a.",
            search_text="Class 10 | Chapter 4: Quadratic Equations | Page 5 | Quadratic formula discriminant",
        )
    ]
    idx_dir = tmp_path / "idx"
    data_dir = tmp_path / "data"
    build_hybrid_index(chunks, index_dir=idx_dir, embedding_model_name="hash-test", embedder=embedder)
    retriever = HybridRetriever(index_dir=idx_dir, embedding_model_name="hash-test", embedder=embedder)
    settings = Settings(
        openrouter_api_key="",
        openrouter_model="openrouter/free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        ncert_data_dir=tmp_path,
        embedding_model="hash-test",
        index_dir=idx_dir,
        processed_dir=data_dir,
        top_k=3,
        cache_db_path=data_dir / "cache.db",
    )
    web_app.state.settings = settings
    web_app.state.store = None
    web_app.state.retriever = retriever
    web_app.state.rag = MathsRAGPipeline(settings=settings, retriever=retriever, completer=FakeQuizCompleter())

    client = TestClient(web_app.app)
    quiz_res = client.post("/api/quiz", json={"topic": "Quadratic Equations", "class_num": 10, "num_questions": 5})
    assert quiz_res.status_code == 200
    assert len(quiz_res.json()["questions"]) == 5

    # 3. Verify extract_question_from_image and POST /api/ocr-image
    img = Image.new("RGB", (520, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.text((24, 42), "SOLVE X + 5 = 12", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    res_ocr = extract_question_from_image(png_bytes, ocr_provider=LocalRapidOCR())
    assert "SOLVE" in res_ocr["extracted_text"].upper() or "12" in res_ocr["extracted_text"]

    bad_img = client.post("/api/ocr-image", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert bad_img.status_code == 400

    good_img = client.post(
        "/api/ocr-image",
        data={"use_vision": "false"},
        files={"file": ("problem.png", png_bytes, "image/png")},
    )
    assert good_img.status_code == 200
    assert "extracted_text" in good_img.json()


def test_part1_saas_features_end_to_end(tmp_path: Path):
    import json
    from fastapi.testclient import TestClient
    import app as web_app
    from src.cache import AnswerCache
    from src.chunker import ChunkRecord
    from src.config import Settings
    from src.indexer import build_hybrid_index
    from src.mastery import MasteryTracker
    from src.rag import MathsRAGPipeline
    from src.retriever import HybridRetriever
    from src.subject_store import ALLOWED_SUBJECTS, SubjectStore

    assert {"physics", "chemistry", "biology", "pyqs"}.issubset(set(ALLOWED_SUBJECTS))

    # 1. Language-isolated cache keys
    k_en = AnswerCache.make_key("Bayes Theorem", 12, "exact", "simple", True, "m1", "mathematics", "english")
    k_hi = AnswerCache.make_key("Bayes Theorem", 12, "exact", "simple", True, "m1", "mathematics", "hinglish")
    assert k_en != k_hi

    # 2. Fake multi-purpose completer for Grader, Worksheet, and Bots
    class SmartCompleter:
        def complete(self, messages, model, temperature):
            joined = " ".join(m["content"] for m in messages)
            if "CBSE Board Examiner" in joined:
                return json.dumps(
                    {
                        "awarded_marks": 3.5,
                        "max_marks": 4,
                        "verdict": "Mostly Correct",
                        "steps_correct": ["Formula D = b^2 - 4ac is correct"],
                        "marks_deducted": ["(-0.5 mark) Missing final unit/conclusion"],
                        "examiner_tip": "Box your final roots clearly.",
                        "model_answer": "Using $D = b^2 - 4ac$, $x = 1$ or $x = 2$.",
                    }
                )
            if "NCERT exam worksheet" in joined:
                return json.dumps(
                    {
                        "title": "Class 10 Quadratics Board Worksheet",
                        "questions": [
                            {
                                "section": "Section A (MCQ)",
                                "marks": 1,
                                "question": "If $D = 0$, roots of $ax^2+bx+c=0$ are?",
                                "options": ["Equal & Real", "Unequal", "Imaginary", "Zero"],
                                "answer": "Equal & Real because discriminant is zero.",
                                "citation": "Class 10 | Ch 4 | p.4",
                            },
                            {
                                "section": "Section B (Short)",
                                "marks": 3,
                                "question": "Solve $x^2 - 5x + 6 = 0$.",
                                "options": [],
                                "answer": "$(x-2)(x-3)=0 \\Rightarrow x=2, 3$.",
                                "citation": "Class 10 | Ch 4 | p.7",
                            },
                        ],
                    }
                )
            return "Dekho, Quadratic Formula $x = (-b \\pm \\sqrt{b^2-4ac})/(2a)$ hai. [Class 10 | Ch 4 | p.5]"

    embedder = HashEmbedder()
    chunks = [
        ChunkRecord(
            chunk_id="p1",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=4,
            chapter_title="Chapter 4: Quadratic Equations",
            page_num=5,
            file_name="jemh104.pdf",
            section_type="concept",
            text="Quadratic Formula and Discriminant D = b^2 - 4ac gives real equal roots when D = 0.",
            search_text="Class 10 | Chapter 4 Quadratic Equations | discriminant roots",
        )
    ]
    idx_dir = tmp_path / "index"
    data_dir = tmp_path / "data"
    build_hybrid_index(chunks, index_dir=idx_dir, embedding_model_name="hash-test", embedder=embedder)

    settings = Settings(
        openrouter_api_key="",
        openrouter_model="openrouter/free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        ncert_data_dir=tmp_path,
        embedding_model="hash-test",
        index_dir=idx_dir,
        processed_dir=data_dir,
        top_k=3,
        cache_db_path=data_dir / "answer_cache.db",
        indexes_dir=tmp_path / "indexes",
        uploads_dir=tmp_path / "uploads",
        enable_ocr=False,
    )
    completer = SmartCompleter()
    store = SubjectStore(settings=settings, embedder=embedder, completer=completer)
    web_app.state.settings = settings
    web_app.state.store = store
    web_app.state.mastery = MasteryTracker(data_dir / "mastery.db")
    web_app.state.tiers = None
    web_app.state.retriever = store.retrievers["mathematics"]
    web_app.state.rag = store.rags["mathematics"]

    client = TestClient(web_app.app)

    # 3. Mastery heatmap record & weak-topic recommendation
    r_m1 = client.post(
        "/api/mastery/record",
        json={"subject": "mathematics", "class_num": 10, "topic": "Triangles", "correct_count": 4, "total_count": 5},
    )
    r_m2 = client.post(
        "/api/mastery/record",
        json={"subject": "mathematics", "class_num": 10, "topic": "Probability", "correct_count": 1, "total_count": 5},
    )
    assert r_m1.status_code == 200 and r_m2.status_code == 200
    m_sum = client.get("/api/mastery").json()
    assert m_sum["streak_days"] >= 1
    assert m_sum["recommended_topic"]["topic"] == "Probability"
    assert m_sum["recommended_topic"]["band"] == "needs_work"

    # 4. CBSE Handwritten Answer Grader
    g_res = client.post(
        "/api/grade-answer",
        data={
            "question": "Solve x^2 - 5x + 6 = 0",
            "student_text": "D = 25 - 24 = 1. x = 2, 3.",
            "max_marks": "4",
            "subject": "mathematics",
            "class_num": "10",
            "language": "hinglish",
        },
    )
    assert g_res.status_code == 200
    assert g_res.json()["awarded_marks"] == 3.5

    # 5. Teacher Worksheet & Dual PDF Generation
    ws_res = client.post(
        "/api/worksheet",
        json={"topics": "Quadratic Equations", "subject": "mathematics", "class_num": 10, "num_mcq": 1, "num_short": 1, "num_long": 0},
    )
    assert ws_res.status_code == 200
    ws_data = ws_res.json()
    assert ws_data["max_marks"] == 4
    q_pdf = client.post("/api/worksheet/pdf", json={"worksheet": ws_data, "include_solutions": False})
    s_pdf = client.post("/api/worksheet/pdf", json={"worksheet": ws_data, "include_solutions": True})
    assert q_pdf.status_code == 200 and q_pdf.content.startswith(b"%PDF-")
    assert s_pdf.status_code == 200 and s_pdf.content.startswith(b"%PDF-") and len(s_pdf.content) >= len(q_pdf.content)

    # 6. Bulk folder ingest into physics
    phys_dir = tmp_path / "NCERT_Physics" / "Class_11"
    phys_dir.mkdir(parents=True)
    (phys_dir / "laws_of_motion.txt").write_text("Newton second law states F = ma and momentum p = mv.", encoding="utf-8")
    f_res = client.post("/api/ingest-folder", json={"subject": "physics", "folder_path": str(tmp_path / "NCERT_Physics")})
    assert f_res.status_code == 200 and f_res.json()["subject"] == "physics"

    # 7. Telegram, WhatsApp webhooks & PWA manifest/service worker
    tg_res = client.post("/api/webhook/telegram", json={"message": {"chat": {"id": 99}, "text": "/class 10 /lang hinglish Quadratic Formula"}})
    assert tg_res.status_code == 200 and "Quadratic" in tg_res.json()["reply"]

    wa_verify = client.get("/api/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=ncert-rag-verify&hub.challenge=hello123")
    assert wa_verify.status_code == 200 and wa_verify.text == "hello123"

    wa_msg = client.post("/api/webhook/whatsapp", data={"Body": "/class 10 Quadratic Formula", "From": "whatsapp:+910000"})
    assert wa_msg.status_code == 200 and "<Response><Message>" in wa_msg.text

    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/sw.js").status_code == 200


def test_free_and_pro_tiers_and_quotas(tmp_path: Path):
    import hashlib
    import hmac
    import json
    from fastapi.testclient import TestClient
    import app as web_app
    from src.chunker import ChunkRecord
    from src.config import Settings
    from src.indexer import build_hybrid_index
    from src.rag import MathsRAGPipeline
    from src.retriever import HybridRetriever
    from src.tiers import TierManager

    class OkCompleter:
        def complete(self, messages, model, temperature):
            joined = " ".join(m["content"] for m in messages)
            if "CBSE Board Examiner" in joined:
                return json.dumps(
                    {
                        "awarded_marks": 4,
                        "max_marks": 4,
                        "verdict": "Correct",
                        "steps_correct": ["Step 1 clear"],
                        "marks_deducted": [],
                        "examiner_tip": "Good.",
                        "model_answer": "$x = 5$.",
                    }
                )
            return (
                "Bayes Theorem relates conditional probability cleanly across dependent events: "
                "$P(E_i|A) = \\frac{P(E_i)P(A|E_i)}{\\sum P(E_j)P(A|E_j)}$. [Class 12 | Probability | p.2]"
            )

    embedder = HashEmbedder()
    chunks = [
        ChunkRecord(
            chunk_id="t1",
            class_num=12,
            book_name="Mathematics (Class 12)",
            part=2,
            doc_type="chapter",
            chapter_num=7,
            chapter_title="Chapter 7: Probability",
            page_num=2,
            file_name="lemh207.pdf",
            section_type="concept",
            text="Bayes Theorem formula P(E_i|A) = P(E_i)P(A|E_i)/sum P(E_j)P(A|E_j).",
            search_text="Class 12 | Probability Bayes Theorem",
        )
    ]
    idx_dir = tmp_path / "idx"
    data_dir = tmp_path / "data"
    build_hybrid_index(chunks, index_dir=idx_dir, embedding_model_name="hash-test", embedder=embedder)
    ret = HybridRetriever(index_dir=idx_dir, embedding_model_name="hash-test", embedder=embedder)
    settings = Settings(
        openrouter_api_key="",
        openrouter_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        ncert_data_dir=tmp_path,
        embedding_model="hash-test",
        index_dir=idx_dir,
        processed_dir=data_dir,
        top_k=3,
        cache_db_path=data_dir / "cache.db",
        pro_access_code="TEST-PRO-KEY",
        razorpay_webhook_secret="rzp-secret-123",
    )
    web_app.state.settings = settings
    web_app.state.store = None
    web_app.state.tiers = TierManager(data_dir / "tiers.db", pro_access_code="TEST-PRO-KEY")
    web_app.state.retriever = ret
    web_app.state.rag = MathsRAGPipeline(settings=settings, retriever=ret, completer=OkCompleter())

    client = TestClient(web_app.app)
    hdrs = {"X-Client-Id": "student_free_1"}

    # 1. Starts as Free tier
    t0 = client.get("/api/tier", headers=hdrs)
    assert t0.status_code == 200 and t0.json()["plan"] == "free"
    assert "openai/gpt-4o-mini" not in t0.json()["allowed_models"]

    # 2. Free user blocked from Pro-only model -> 403
    blocked = client.post(
        "/api/ask",
        headers=hdrs,
        json={"question": "Explain Bayes Theorem", "model": "openai/gpt-4o-mini"},
    )
    assert blocked.status_code == 403

    # 3. Free model allowed, cache hit does NOT consume quota
    ok1 = client.post(
        "/api/ask",
        headers=hdrs,
        json={"question": "Explain Bayes Theorem", "model": "openrouter/free"},
    )
    assert ok1.status_code == 200 and ok1.json()["cached"] is False
    ok2 = client.post(
        "/api/ask",
        headers=hdrs,
        json={"question": "Explain Bayes Theorem", "model": "openrouter/free"},
    )
    assert ok2.status_code == 200 and ok2.json()["cached"] is True
    assert client.get("/api/tier", headers=hdrs).json()["usage"]["ask"]["used"] == 1

    # 4. Daily Free grader quota = 1 -> second call returns 429
    g1 = client.post("/api/grade-answer", headers=hdrs, data={"student_text": "x=5", "max_marks": "4"})
    assert g1.status_code == 200
    g2 = client.post("/api/grade-answer", headers=hdrs, data={"student_text": "x=5", "max_marks": "4"})
    assert g2.status_code == 429

    # 5. License upgrade -> Pro tier unlocks Pro models & resets limits to 50/day
    bad_up = client.post("/api/tier/upgrade", headers=hdrs, json={"license_key": "WRONG"})
    assert bad_up.status_code == 403

    good_up = client.post("/api/tier/upgrade", headers=hdrs, json={"license_key": "TEST-PRO-KEY"})
    assert good_up.status_code == 200 and good_up.json()["plan"] == "pro"
    assert "openai/gpt-4o-mini" in good_up.json()["allowed_models"]

    pro_ask = client.post(
        "/api/ask",
        headers=hdrs,
        json={"question": "Explain Bayes Theorem in short", "model": "openai/gpt-4o-mini"},
    )
    assert pro_ask.status_code == 200
    g3 = client.post("/api/grade-answer", headers=hdrs, data={"student_text": "x=5", "max_marks": "8"})
    assert g3.status_code == 200

    # 6. Razorpay webhook HMAC verification auto-upgrades target client_id
    rzp_payload = json.dumps(
        {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"notes": {"client_id": "stu_rzp_99"}}}},
        }
    ).encode("utf-8")
    bad_wh = client.post("/api/webhook/razorpay", content=rzp_payload, headers={"X-Razorpay-Signature": "bad"})
    assert bad_wh.status_code == 403
    good_sig = hmac.new(b"rzp-secret-123", rzp_payload, hashlib.sha256).hexdigest()
    good_wh = client.post("/api/webhook/razorpay", content=rzp_payload, headers={"X-Razorpay-Signature": good_sig})
    assert good_wh.status_code == 200 and good_wh.json()["plan"] == "pro"
    assert client.get("/api/tier", headers={"X-Client-Id": "stu_rzp_99"}).json()["plan"] == "pro"

    # 7. Deep Research tutor mode works with use_cache=False
    res_research = client.post(
        "/api/ask",
        headers=hdrs,
        json={"question": "Bayes Theorem deep proof", "tutor_mode": "research", "top_k": 10, "use_cache": False},
    )
    assert res_research.status_code == 200 and res_research.json()["tutor_mode"] == "research"

    # 8. Downgrade back to Free works cleanly
    down = client.post("/api/tier/downgrade", headers=hdrs)
    assert down.status_code == 200 and down.json()["plan"] == "free"


def test_truncation_cache_skip_and_stream_fallback(tmp_path: Path):
    """Truncated length completions must not cache, and early-failing streams must fall back."""
    class TruncatingOrFlakyCompleter:
        def __init__(self) -> None:
            self.last_finish_reason = "stop"
            self.calls = 0

        def complete(self, messages, model, temperature):
            self.calls += 1
            self.last_finish_reason = "length"
            return "Truncated explanation that ran out of tokens mid sentence " * 4

        def stream(self, messages, model, temperature):
            self.calls += 1
            if model == "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free":
                yield "Hi"  # < 40 chars buffered before upstream failure
                raise RuntimeError("429 Rate limit reached")
            self.last_finish_reason = "stop"
            yield "Fallback model succeeded cleanly with full explanation and citation [Class 10 | Triangles | Page 7]."

    pdf_file = tmp_path / "jemh106.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n%test\n")
    pages = [
        PageRecord(
            doc_id="c10_p1_jemh106_pg7",
            file_path=str(pdf_file),
            file_name="jemh106.pdf",
            class_num=10,
            book_name="Mathematics (Class 10)",
            part=1,
            doc_type="chapter",
            chapter_num=6,
            chapter_title="Chapter 6: TRIANGLES",
            page_num=7,
            text="Theorem 6.1: Basic Proportionality Theorem states parallel line divides sides proportionally.",
        )
    ]
    data_dir = tmp_path / "data"
    index_dir = tmp_path / "index"
    chunks = build_chunks(pages, output_dir=data_dir)
    embedder = HashEmbedder()
    build_hybrid_index(chunks, index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder)

    settings = Settings(
        openrouter_api_key="test-key",
        openrouter_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        ncert_data_dir=tmp_path,
        embedding_model="hash-test",
        index_dir=index_dir,
        processed_dir=data_dir,
        top_k=2,
        cache_db_path=data_dir / "cache.db",
    )
    completer = TruncatingOrFlakyCompleter()
    rag = MathsRAGPipeline(
        settings=settings,
        retriever=HybridRetriever(index_dir=index_dir, embedding_model_name="hash-test", embedder=embedder),
        completer=completer,
        cache=AnswerCache(data_dir / "cache.db"),
    )

    # Sync call ending in finish_reason=='length' should NOT be persisted to cache
    rag.ask("Basic Proportionality Theorem", class_num=10)
    assert rag.cache.stats().entries == 0

    # Stream call failing after 2 chars should buffer & fall back seamlessly to backup model and cache it
    events = list(rag.ask_stream("Basic Proportionality Theorem", class_num=10))
    done_evt = [e for e in events if e["event"] == "done"][-1]
    assert done_evt["model_used"] != "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
    assert rag.cache.stats().entries == 1
