"""
app.py - the web server for the Vercel version of the RAG app (FastAPI).

Vercel finds this file automatically because it is named app.py and defines a
FastAPI object called `app`.

Run it on your own computer with:
    uvicorn app:app --reload
and open http://localhost:8000

The app works with NO API key ("local mode"). If OPENROUTER_API_KEY is set,
it uses real embeddings and an LLM ("AI mode"). If an AI call fails, it falls
back to local mode instead of showing an error.

Endpoints:
    GET  /                 the web page (web/index.html)
    GET  /sample.pdf       the sample document (The Hive Handbook)
    GET  /api/status       which mode is active (never shows the keys)
    POST /api/index        steps 2-4 for an uploaded file
    POST /api/sample       steps 2-4 for the built-in sample (cached)
    POST /api/embed-query  step 7: embed the question with the same model
    POST /api/answer       steps 9-10: write the answer from the chunks
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

import rag_web

load_dotenv()  # read API keys from .env when running locally
log = logging.getLogger("rag")

HERE = Path(__file__).parent
SAMPLE_PDF = HERE / "sample_data" / "the_hive_handbook.pdf"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024  # Vercel accepts request bodies up to 4.5 MB

app = FastAPI(title="RAG Explainer")


def ai_available() -> bool:
    """AI embeddings need a working OpenRouter key (xAI has no embeddings API we use)."""
    return rag_web.usable("openrouter")


def _keys() -> dict:
    return {"openrouter": rag_web.key_status("openrouter"), "grok": rag_web.key_status("grok")}


KEY_HELP = {
    "missing": "No key set.",
    "valid": "Key detected and working.",
    "invalid": "Key detected but rejected by the provider. Check it was copied fully, then redeploy.",
    "unreachable": "Key detected, but we couldn't verify it right now. We'll still try it.",
}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(HERE / "web" / "index.html")


@app.get("/sample.pdf", include_in_schema=False)
def sample_pdf():
    return FileResponse(SAMPLE_PDF, media_type="application/pdf", filename=SAMPLE_PDF.name,
                        content_disposition_type="inline")


@app.get("/api/status")
def status():
    """Tell the page which mode is active and whether keys work (never the keys themselves)."""
    keys = _keys()
    return {
        "mode": "ai" if keys["openrouter"] in ("valid", "unreachable") else "local",
        "embedding_model": rag_web.embedding_model() if ai_available() else "TF-IDF (local)",
        "keys": {p: {"status": s, "help": KEY_HELP[s]} for p, s in keys.items()},
        "providers": {
            "openrouter": {"ready": keys["openrouter"] in ("valid", "unreachable"), "model": rag_web.llm_settings("openrouter")[2]},
            "grok": {"ready": keys["grok"] in ("valid", "unreachable"), "model": rag_web.llm_settings("grok")[2]},
        },
    }


@app.get("/api/health")
def health():
    """Quick check you can open in a browser: /api/health"""
    keys = _keys()
    return {"ok": True, "mode": "ai" if ai_available() else "local",
            "openrouter_key": keys["openrouter"], "xai_key": keys["grok"]}


# ---------------------------------------------------------------------------
# INDEX: steps 2-4 (step 5, storing the vectors, happens in the browser)
# ---------------------------------------------------------------------------
def _index_bytes(data: bytes, filename: str, chunk_size: int, chunk_overlap: int) -> dict:
    if not 50 <= chunk_size <= 5000:
        raise HTTPException(400, "Chunk size must be between 50 and 5,000 characters.")
    if not 0 <= chunk_overlap < chunk_size:
        raise HTTPException(400, "Chunk overlap must be smaller than the chunk size.")

    try:
        pages = rag_web.extract_pages(data, filename)  # step 2
    except Exception:
        log.exception("extract failed")
        raise HTTPException(400, "We couldn't read this file. Please try a different PDF.")
    if not pages:
        raise HTTPException(400, "This file has no selectable text. It may be a scanned image. Please try a text-based PDF.")

    chunks = rag_web.chunk_pages(pages, chunk_size, chunk_overlap)  # step 3
    texts = [c["text"] for c in chunks]

    # Step 4: AI embeddings if we can, otherwise local TF-IDF vectors.
    mode, notice, local_model = "local", None, None
    if ai_available():
        try:
            for chunk, vector in zip(chunks, rag_web.embed_texts(texts)):
                chunk["embedding"] = vector
            mode = "ai"
        except Exception:
            log.exception("embedding API failed, falling back to local mode")
            notice = "The AI embedding service didn't respond, so we switched to local mode."
    if mode == "local":
        local_model = rag_web.build_local_model(texts)
        for chunk in chunks:
            chunk["embedding"] = rag_web.local_vector(chunk["text"], local_model)

    return {
        "filename": filename,
        "pages": len(pages),
        "mode": mode,
        "notice": notice,
        "embedding_model": rag_web.embedding_model() if mode == "ai" else "TF-IDF (local)",
        "local_model": local_model,  # the vocabulary + weights, needed to embed questions
        "chunks": chunks,
    }


@app.post("/api/index")
async def index_document(file: UploadFile = File(...), chunk_size: int = Form(500), chunk_overlap: int = Form(100)):
    """Index a file the visitor uploaded."""
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "This file is over 4 MB. Please choose a smaller PDF.")
    return _index_bytes(data, file.filename or "upload.pdf", chunk_size, chunk_overlap)


# Indexing the sample gives the same result for the same settings, so keep it
# in memory while the server stays warm.
_sample_cache: dict[tuple, dict] = {}


@app.post("/api/sample")
def index_sample(chunk_size: int = Form(500), chunk_overlap: int = Form(100)):
    key = (chunk_size, chunk_overlap, ai_available())
    if key not in _sample_cache:
        result = _index_bytes(SAMPLE_PDF.read_bytes(), SAMPLE_PDF.name, chunk_size, chunk_overlap)
        if result["notice"]:
            return result  # don't cache a fallback result
        _sample_cache[key] = result
    return _sample_cache[key]


# ---------------------------------------------------------------------------
# ASK: step 7 (embed the question with the SAME model as the chunks)
# ---------------------------------------------------------------------------
class LocalModel(BaseModel):
    type: str = "tfidf"
    vocab: list[str]
    idf: list[float]


class QueryIn(BaseModel):
    question: str
    mode: str = "local"
    local_model: LocalModel | None = None


@app.post("/api/embed-query")
def embed_query(body: QueryIn):
    if not body.question.strip():
        raise HTTPException(400, "Please type a question.")
    if body.mode == "local":
        if not body.local_model:
            raise HTTPException(400, "Please index a document first.")
        return {"embedding": rag_web.local_vector(body.question, body.local_model.model_dump(), is_query=True)}
    try:
        return {"embedding": rag_web.embed_texts([body.question])[0]}
    except Exception:
        log.exception("query embedding failed")
        raise HTTPException(502, "The AI embedding service didn't respond. Please try again in a moment.")


# ---------------------------------------------------------------------------
# ASK: steps 9-10 (answer only from the retrieved chunks)
# ---------------------------------------------------------------------------
class ChunkIn(BaseModel):
    chunk_id: int
    page: int
    text: str


class AnswerIn(BaseModel):
    question: str
    chunks: list[ChunkIn]  # only the chunks that passed the similarity threshold
    provider: str = "openrouter"
    local_model: LocalModel | None = None  # local mode: helps pick the best sentences


NOT_FOUND_MESSAGE = ("The closest chunks don't actually answer this question, so I won't guess. "
                     "Try asking about something the document covers.")


@app.post("/api/answer")
def answer(body: AnswerIn):
    chunks = [c.model_dump() for c in body.chunks]
    if not chunks:
        return {"ok": False, "answer_mode": "none", "answer": NOT_FOUND_MESSAGE}

    notice = None
    if rag_web.has_llm_key(body.provider):
        try:
            reply = rag_web.ask_llm(rag_web.build_prompt(body.question, chunks), body.provider)
            if rag_web.NOT_FOUND_TOKEN in reply:
                return {"ok": False, "answer_mode": "ai", "answer": NOT_FOUND_MESSAGE}
            return {"ok": True, "answer_mode": "ai", "answer": reply}
        except Exception:
            log.exception("LLM failed, falling back to extractive answer")
            notice = "The AI model didn't respond, so this answer is quoted straight from the document."

    # Local mode: quote the best-matching sentences.
    model = body.local_model.model_dump() if body.local_model else None
    quoted = rag_web.extractive_answer(body.question, chunks, model)
    if not quoted:
        return {"ok": False, "answer_mode": "extractive", "answer": NOT_FOUND_MESSAGE, "notice": notice}
    return {"ok": True, "answer_mode": "extractive", "answer": quoted, "notice": notice}
