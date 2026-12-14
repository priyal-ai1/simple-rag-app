"""
app.py - the web server for the Vercel version of the RAG app (FastAPI).

Vercel finds this file automatically because it is named app.py and defines a
FastAPI object called `app`.

Run it on your own computer with:
    uvicorn app:app --reload
and open http://localhost:8000

Endpoints:
    GET  /                 the web page (web/index.html)
    GET  /sample.pdf       the sample document
    GET  /api/status       which API keys are set (never the keys themselves)
    POST /api/index        steps 2-4: extract, chunk, embed an uploaded file
    POST /api/sample       the same, for the built-in sample document (cached)
    POST /api/embed-query  step 7: embed the question with the same model
    POST /api/answer       step 9: send the retrieved chunks to the LLM
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

import rag_web

load_dotenv()  # read API keys from .env when running locally

HERE = Path(__file__).parent
SAMPLE_PDF = HERE / "sample_data" / "Wireshark_Essentials_ECCU_deck.pdf"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024  # Vercel accepts request bodies up to 4.5 MB

app = FastAPI(title="Simple RAG Explainer")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(HERE / "web" / "index.html")


@app.get("/sample.pdf", include_in_schema=False)
def sample_pdf():
    return FileResponse(SAMPLE_PDF, media_type="application/pdf", filename=SAMPLE_PDF.name)


@app.get("/api/status")
def status():
    """Tell the page which providers are ready, so it can warn early."""
    return {
        "openrouter_key": bool(os.getenv("OPENROUTER_API_KEY")),
        "grok_key": bool(os.getenv("XAI_API_KEY")),
        "embedding_model": rag_web.embedding_model(),
        "llm_models": {"openrouter": rag_web.llm_settings("openrouter")[2],
                       "grok": rag_web.llm_settings("grok")[2]},
    }


def _index_bytes(data: bytes, filename: str, chunk_size: int, chunk_overlap: int) -> dict:
    """INDEX phase, steps 2-4. Step 5 (storing the vectors) happens in the browser."""
    if not 0 <= chunk_overlap < chunk_size:
        raise HTTPException(400, "Chunk overlap must be smaller than chunk size.")

    try:
        pages = rag_web.extract_pages(data, filename)  # step 2
    except Exception as err:
        raise HTTPException(400, f"Could not read this file: {err}")
    if not pages:
        raise HTTPException(400, "No selectable text found (the file may be scanned images).")

    chunks = rag_web.chunk_pages(pages, chunk_size, chunk_overlap)  # step 3
    try:
        vectors = rag_web.embed_texts([c["text"] for c in chunks])  # step 4
    except Exception as err:
        raise HTTPException(502, f"Embedding failed: {err}")
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector

    return {
        "filename": filename,
        "pages": len(pages),
        "embedding_model": rag_web.embedding_model(),
        "chunks": chunks,
    }


@app.post("/api/index")
async def index_document(
    file: UploadFile = File(...),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(100),
):
    """Index a file the visitor uploaded."""
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 4 MB, which is Vercel's upload limit.")
    return _index_bytes(data, file.filename or "upload.pdf", chunk_size, chunk_overlap)


# Indexing the sample gives the same result every time for the same settings,
# so we keep the results in memory while the server stays warm.
_sample_cache: dict[tuple[int, int, str], dict] = {}


@app.post("/api/sample")
def index_sample(chunk_size: int = Form(500), chunk_overlap: int = Form(100)):
    """Index the built-in sample deck, so visitors can try the app without uploading."""
    key = (chunk_size, chunk_overlap, rag_web.embedding_model())
    if key not in _sample_cache:
        _sample_cache[key] = _index_bytes(SAMPLE_PDF.read_bytes(), SAMPLE_PDF.name, chunk_size, chunk_overlap)
    return _sample_cache[key]


class QueryIn(BaseModel):
    question: str


@app.post("/api/embed-query")
def embed_query(body: QueryIn):
    """ASK phase, step 7: the question goes through the SAME embedding model."""
    if not body.question.strip():
        raise HTTPException(400, "Please type a question.")
    try:
        return {"embedding": rag_web.embed_texts([body.question])[0],
                "embedding_model": rag_web.embedding_model()}
    except Exception as err:
        raise HTTPException(502, f"Embedding failed: {err}")


class ChunkIn(BaseModel):
    chunk_id: int
    page: int
    text: str


class AnswerIn(BaseModel):
    question: str
    chunks: list[ChunkIn]  # only the chunks that passed the similarity threshold
    provider: str = "openrouter"


@app.post("/api/answer")
def answer(body: AnswerIn):
    """ASK phase, step 9: the LLM may only use the chunks we send it."""
    if not body.chunks:
        return {"ok": False, "answer": "No relevant chunks were found, so there is nothing to answer from."}
    messages = rag_web.build_prompt(body.question, [c.model_dump() for c in body.chunks])
    try:
        reply = rag_web.ask_llm(messages, body.provider)
    except Exception as err:
        raise HTTPException(502, f"LLM call failed: {err}")
    if rag_web.NOT_FOUND_TOKEN in reply:
        return {"ok": False, "answer": (
            "Sorry, the related chunks don't actually answer this question, so I won't guess. "
            "Try asking about something covered in the document.")}
    return {"ok": True, "answer": reply}
