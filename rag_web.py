"""
rag_web.py - the RAG pipeline for the Vercel (web) version of the app.

Vercel runs Python as short-lived "serverless functions": each request starts,
does its job and stops. Nothing stays in memory between requests and there is
no disk to keep a database on. So this version differs from the Streamlit one
(streamlit_app/) in two ways:

  * Embeddings come from an API (OpenRouter), not a local model.
  * The "vector store" lives in your browser: after indexing, the chunks and
    their vectors are sent to the page, and the page searches them. It does the
    same job ChromaDB does in the Streamlit version (step 5 and step 8).

The 10 steps of the diagram map to the code like this:

    INDEX   1 Upload a PDF ............ web/index.html (file input)
            2 Extract text ............ extract_pages()
            3 Split into chunks ....... chunk_text() / chunk_pages()
            4 Generate embeddings ..... embed_texts()
            5 Store vectors ........... returned to the browser, kept in memory
    ASK     6 Accept a user query ..... web/index.html (text box)
            7 Query embedding ......... embed_texts() with the SAME model
            8 Retrieve chunks ......... cosine similarity (in the browser, and
                                        cosine_similarity() here for reference)
            9 Pass context to the LLM . build_prompt() + ask_llm()
           10 Answer with sources ..... the page shows the answer + chunks
"""

from __future__ import annotations

import io
import math
import os

import pymupdf  # PyMuPDF, for reading PDFs

# The LLM is told to reply with exactly this text when the chunks don't
# contain the answer. The app checks for it and shows an error instead.
NOT_FOUND_TOKEN = "NOT_FOUND_IN_DOCUMENT"

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


# ---------------------------------------------------------------------------
# STEP 2: Extract text
# ---------------------------------------------------------------------------
def extract_pages(file_bytes: bytes, filename: str) -> list[tuple[int, str]]:
    """Return a list of (page_number, text). Supports .pdf, and .pptx as a bonus."""
    if filename.lower().endswith(".pptx"):
        return _extract_pptx(file_bytes)

    pages = []
    with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
        for page_index, page in enumerate(doc, start=1):
            text = _clean(page.get_text("text"))
            if text:  # skip pages with no text (e.g. only pictures)
                pages.append((page_index, text))
    return remove_repeated_lines(pages)


def _extract_pptx(file_bytes: bytes) -> list[tuple[int, str]]:
    """Bonus: read the text of every slide in a PowerPoint file."""
    from pptx import Presentation

    prs = Presentation(io.BytesIO(file_bytes))
    pages = []
    for slide_index, slide in enumerate(prs.slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
        text = _clean("\n".join(parts))
        if text:
            pages.append((slide_index, text))
    return pages


def remove_repeated_lines(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """
    Drop "boilerplate": lines that are only a page number, and lines (like a
    footer URL) that appear on more than half of the pages. They carry no
    meaning but would end up in every chunk and confuse the search.
    """
    if len(pages) < 3:
        return pages
    counts: dict[str, int] = {}
    for _, text in pages:
        for line in set(text.splitlines()):
            counts[line] = counts.get(line, 0) + 1
    repeated = {line for line, n in counts.items() if n > len(pages) / 2}
    cleaned = []
    for page_number, text in pages:
        lines = [l for l in text.splitlines() if l not in repeated and not l.strip().isdigit()]
        if lines:
            cleaned.append((page_number, "\n".join(lines)))
    return cleaned


def _clean(text: str) -> str:
    """Collapse extra spaces and blank lines."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


# ---------------------------------------------------------------------------
# STEP 3: Split into chunks
# ---------------------------------------------------------------------------
def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """
    Split text into pieces of about `chunk_size` characters, where the last
    `overlap` characters of one chunk are repeated at the start of the next.

    Example with chunk_size=10, overlap=3:
        "abcdefghijklmnop" -> "abcdefghij", "hijklmnop"   ("hij" is shared)
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be at least 0 and smaller than chunk_size")

    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        # Don't cut a word in half: move the cut back to the last space/newline
        # in the second half of the chunk, if there is one.
        if end < len(text):
            cut = max(text.rfind(" ", start + chunk_size // 2, end),
                      text.rfind("\n", start + chunk_size // 2, end))
            if cut > start:
                end = cut
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)  # step back to create the overlap
    return chunks


def chunk_pages(pages: list[tuple[int, str]], chunk_size: int, overlap: int) -> list[dict]:
    """Chunk each page on its own, so every chunk knows its page number."""
    chunks: list[dict] = []
    for page_number, page_text in pages:
        for piece in chunk_text(page_text, chunk_size, overlap):
            chunks.append({"chunk_id": len(chunks) + 1, "page": page_number, "text": piece})
    return chunks


# ---------------------------------------------------------------------------
# STEP 4 + 7: Embeddings (the SAME model for chunks and questions)
# ---------------------------------------------------------------------------
def embedding_model() -> str:
    return os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small")


def _openrouter_client():
    from openai import OpenAI

    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not set. Add it in Vercel under "
            "Project Settings > Environment Variables, then redeploy."
        )
    return OpenAI(base_url=OPENROUTER_BASE_URL, api_key=key)


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Turn each text into a vector (a list of numbers) using OpenRouter."""
    client = _openrouter_client()
    vectors: list[list[float]] = []
    batch_size = 100  # send at most 100 texts per API call
    for i in range(0, len(texts), batch_size):
        response = client.embeddings.create(model=embedding_model(), input=texts[i:i + batch_size])
        # Round to 5 decimals: same search quality, much smaller to send around.
        vectors.extend([round(x, 5) for x in item.embedding] for item in response.data)
    return vectors


# ---------------------------------------------------------------------------
# STEP 8 (reference): how similarity is measured
# ---------------------------------------------------------------------------
def cosine_similarity(a: list[float], b: list[float]) -> float:
    """
    1.0 = same direction (same meaning), 0 = unrelated.
    The browser runs exactly this formula in JavaScript to rank the chunks.
    """
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


# ---------------------------------------------------------------------------
# STEP 9: Pass the context to the LLM
# ---------------------------------------------------------------------------
def build_prompt(question: str, chunks: list[dict]) -> list[dict]:
    """Strict rules + the retrieved chunks + the question."""
    context = "\n\n".join(f"[Chunk #{c['chunk_id']}, page {c['page']}]\n{c['text']}" for c in chunks)
    system = (
        "You answer questions using ONLY the document chunks provided. "
        "Do not use any outside knowledge. "
        "After each fact, cite the chunk it came from like [Chunk #3]. "
        f"If the chunks do not contain the answer, reply with exactly: {NOT_FOUND_TOKEN}"
    )
    user = f"Document chunks:\n\n{context}\n\nQuestion: {question}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def llm_settings(provider: str) -> tuple[str, str, str]:
    """(base_url, api_key, model). OpenRouter and Grok both speak the OpenAI format."""
    if provider == "grok":
        return "https://api.x.ai/v1", os.getenv("XAI_API_KEY", ""), os.getenv("GROK_MODEL", "grok-3-mini")
    return OPENROUTER_BASE_URL, os.getenv("OPENROUTER_API_KEY", ""), os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")


def ask_llm(messages: list[dict], provider: str) -> str:
    from openai import OpenAI

    base_url, key, model = llm_settings(provider)
    if not key:
        name = "XAI_API_KEY" if provider == "grok" else "OPENROUTER_API_KEY"
        raise RuntimeError(f"{name} is not set, so the LLM cannot be called.")
    response = OpenAI(base_url=base_url, api_key=key).chat.completions.create(
        model=model, messages=messages, temperature=0,  # 0 = stick to the facts
    )
    return (response.choices[0].message.content or "").strip()
