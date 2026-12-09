# NCERT Mathematics RAG (Classes 1–12)

Hybrid Retrieval-Augmented Generation (FAISS + BM25 + OpenRouter) for NCERT Mathematics textbooks across Classes 1 to 12, with a FastAPI web interface featuring live animated mathematical operations.

## Features
- **All 12 Classes Indexed:** Automatically parses NCERT filenames (`aejm*` through `lemh*`) into Class 1–12, Part, Chapter, Page, and Section Type (`concept`, `example`, `theorem`, `exercise`, `answers`).
- **Hybrid Search (FAISS + BM25 + RRF):** Combines dense `BAAI/bge-small-en-v1.5` embeddings with math-aware BM25 keyword search so both conceptual questions and exact references (`Exercise 8.3`, `Theorem 6.1`) retrieve accurately.
- **Grade-Aware Filtering:** Query an exact class (`Class 10`), cumulative (`Up to Class 10`), or all classes (`1–12`).
- **OpenRouter Integration:** Uses OpenRouter via the OpenAI SDK (`openai/gpt-4o-mini` default, switchable in `.env` or UI).
- **FastAPI Web UI:** Live animated `0–9` digits performing simultaneous `+ − × ÷`, factoring, `find x`, and formula animations, plus KaTeX math rendering and expandable NCERT textbook citations.

## Setup & Usage
1. Configure `.env` (already set up; see `.env.example`).
2. Build or rebuild the index:
   ```powershell
   python cli.py ingest
   ```
3. Start the FastAPI web app:
   ```powershell
   uvicorn app:app --host 127.0.0.1 --port 8000
   ```
   Open `http://127.0.0.1:8000` in your browser.
4. Or query from the terminal:
   ```powershell
   python cli.py ask "State and explain Theorem 6.1" --class 10
   ```
5. Run tests:
   ```powershell
   python -m pytest tests/test_pipeline.py -v
   ```
