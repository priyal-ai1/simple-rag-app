"""
rag_core.py - all the RAG "brain" logic, with no user interface.

The Streamlit app (app.py) only handles buttons and display. Every real step of
the pipeline lives here, so you can read this file top to bottom and follow the
same 10 steps as the diagram:

    INDEX (when a PDF is uploaded)
      1. Upload a PDF            -> handled by app.py
      2. Extract text            -> extract_pages()
      3. Split into chunks       -> chunk_text() / chunk_pages()
      4. Generate embeddings     -> get_embedding_function()
      5. Store in ChromaDB       -> build_index()

    ASK (for every question)
      6. Accept a user query     -> handled by app.py
      7. Generate query embedding-> done inside retrieve() with the SAME model
      8. Retrieve relevant chunks-> retrieve()
      9. Pass context to the LLM -> build_prompt() + ask_llm()
     10. Answer with sources     -> answer_question() returns answer + chunks
"""

from __future__ import annotations

import hashlib
import io
import re
import os
from dataclasses import dataclass, field

import chromadb
import pymupdf  # PyMuPDF (PDF reading)
from chromadb.utils import embedding_functions

# Where ChromaDB saves its data on disk (a folder next to this file).
CHROMA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chroma_db")

# The LLM is told to reply with exactly this text when the chunks don't
# contain the answer. The app checks for it and shows an error instead.
NOT_FOUND_TOKEN = "NOT_FOUND_IN_DOCUMENT"


# ---------------------------------------------------------------------------
# Small data containers
# ---------------------------------------------------------------------------
@dataclass
class Chunk:
    """One piece of the document, plus where it came from."""

    chunk_id: int  # 1, 2, 3 ... (shown to the user as "Chunk #1")
    page: int  # page (or slide) number the text came from
    text: str


@dataclass
class RetrievedChunk:
    """A chunk returned by a search, plus how similar it is to the question."""

    chunk_id: int
    page: int
    text: str
    similarity: float  # 0 = unrelated, 1 = identical meaning


@dataclass
class RagAnswer:
    """Everything the app needs to show after a question."""

    ok: bool  # False means "could not answer from the document"
    answer: str  # the answer, or the error message to show
    retrieved: list[RetrievedChunk] = field(default_factory=list)  # all chunks found
    used: list[RetrievedChunk] = field(default_factory=list)  # chunks above threshold


# ---------------------------------------------------------------------------
# STEP 2: Extract text
# ---------------------------------------------------------------------------
def extract_pages(file_bytes: bytes, filename: str) -> list[tuple[int, str]]:
    """
    Read the uploaded file and return a list of (page_number, text).

    PDFs are read with PyMuPDF. As a bonus, PowerPoint (.pptx) files are read
    with python-pptx, where each slide counts as one "page".
    """
    if filename.lower().endswith(".pptx"):
        return _extract_pptx(file_bytes)

    pages = []
    with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
        for page_index, page in enumerate(doc, start=1):
            text = page.get_text("text")  # plain text of this page
            text = _clean(text)
            if text:  # skip empty pages (e.g. pure images)
                pages.append((page_index, text))
    return remove_repeated_lines(pages)


def _extract_pptx(file_bytes: bytes) -> list[tuple[int, str]]:
    """Bonus: pull the text out of every slide of a .pptx file."""
    from pptx import Presentation  # imported here so PDF-only users don't need it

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
        lines = [l for l in text.splitlines()
                 if l not in repeated and not re.fullmatch(r"(page\s*)?\d+", l.strip(), re.I)]
        if lines:
            cleaned.append((page_number, unwrap_lines(lines)))
    return cleaned


def unwrap_lines(lines: list[str]) -> str:
    """
    PDFs break sentences across lines. Join a line to the next one when it is
    long and doesn't end a sentence; keep short lines (headings) and bullets
    on their own line.
    """
    out: list[str] = []
    for line in lines:
        starts_new = line.startswith(("•", "-", "*")) or not out
        prev = out[-1] if out else ""
        if not starts_new and len(prev) >= 55 and not prev.rstrip().endswith((".", "!", "?", ":")):
            out[-1] = f"{prev} {line}"
        else:
            out.append(line)
    return "\n".join(out)


def _clean(text: str) -> str:
    """Collapse runs of spaces/newlines so chunks are easier to read."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


# ---------------------------------------------------------------------------
# STEP 3: Split into chunks
# ---------------------------------------------------------------------------
def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """
    Split one long string into pieces of about `chunk_size` characters.

    `overlap` characters from the end of one chunk are repeated at the start
    of the next one, so a sentence cut at a boundary still appears whole in
    at least one chunk.

    Example with chunk_size=10, overlap=3:
        "abcdefghijklmnop" -> "abcdefghij", "hijklmnop"
                                     ^^^ these 3 letters are shared
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be at least 0 and smaller than chunk_size")

    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))

        # Try not to cut a word in half: if we're not at the very end, move
        # the cut back to the last space inside this chunk (if there is one
        # in the second half of the chunk).
        if end < len(text):
            last_space = text.rfind(" ", start + chunk_size // 2, end)
            last_newline = text.rfind("\n", start + chunk_size // 2, end)
            cut = max(last_space, last_newline)
            if cut > start:
                end = cut

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= len(text):
            break
        # Step forward, but go back `overlap` characters to create the overlap.
        next_start = max(end - overlap, start + 1)
        # Don't start the next chunk in the middle of a word.
        while 0 < next_start < end and not text[next_start - 1].isspace():
            next_start += 1
        start = next_start
    return chunks


def chunk_pages(pages: list[tuple[int, str]], chunk_size: int, overlap: int) -> list[Chunk]:
    """Chunk every page separately so each chunk remembers its page number."""
    chunks: list[Chunk] = []
    for page_number, page_text in pages:
        for piece in chunk_text(page_text, chunk_size, overlap):
            chunks.append(Chunk(chunk_id=len(chunks) + 1, page=page_number, text=piece))
    return chunks


# ---------------------------------------------------------------------------
# STEP 4 + 7: Embeddings (the SAME model for chunks and questions)
# ---------------------------------------------------------------------------
def get_embedding_function(provider: str):
    """
    Return a ChromaDB embedding function.

    - "local": ChromaDB's built-in all-MiniLM-L6-v2 model. Free, no API key,
      runs on your laptop (downloads ~80 MB the first time).
    - "openrouter": OpenRouter's embeddings API (OpenAI compatible). Needs
      OPENROUTER_API_KEY. Model chosen by OPENROUTER_EMBEDDING_MODEL.

    ChromaDB calls this function for BOTH the chunks (when we add them) and
    the question (when we query), which guarantees the same model is used.
    Vectors from different models cannot be compared.
    """
    if provider == "openrouter":
        if not os.getenv("OPENROUTER_API_KEY"):
            raise RuntimeError("OPENROUTER_API_KEY is not set (needed for OpenRouter embeddings).")
        return embedding_functions.OpenAIEmbeddingFunction(
            api_key_env_var="OPENROUTER_API_KEY",  # Chroma reads the key from this env var
            api_base="https://openrouter.ai/api/v1",
            model_name=os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
        )
    return embedding_functions.DefaultEmbeddingFunction()


# ---------------------------------------------------------------------------
# STEP 5: Store in ChromaDB
# ---------------------------------------------------------------------------
def collection_name_for(file_bytes: bytes, chunk_size: int, overlap: int, provider: str) -> str:
    """A unique, valid Chroma collection name for this file + settings."""
    digest = hashlib.sha1(file_bytes).hexdigest()[:12]
    return f"doc_{digest}_{chunk_size}_{overlap}_{provider}"


def build_index(chunks: list[Chunk], collection_name: str, provider: str):
    """Embed every chunk and save it in a fresh ChromaDB collection."""
    client = chromadb.PersistentClient(path=CHROMA_DIR)

    # Start clean every time, so old chunks never mix with new ones.
    try:
        client.delete_collection(collection_name)
    except Exception:
        pass  # it didn't exist yet, which is fine

    collection = client.create_collection(
        name=collection_name,
        embedding_function=get_embedding_function(provider),
        # "cosine" lets us turn distance into an easy 0..1 similarity score.
        metadata={"hnsw:space": "cosine"},
    )
    collection.add(
        ids=[str(c.chunk_id) for c in chunks],
        documents=[c.text for c in chunks],
        metadatas=[{"page": c.page, "chunk_id": c.chunk_id} for c in chunks],
    )
    return collection


# ---------------------------------------------------------------------------
# STEP 7 + 8: Embed the question and retrieve the closest chunks
# ---------------------------------------------------------------------------
def retrieve(question: str, collection_name: str, provider: str, top_k: int) -> list[RetrievedChunk]:
    """Find the `top_k` chunks whose meaning is closest to the question."""
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = client.get_collection(
        name=collection_name,
        embedding_function=get_embedding_function(provider),  # same model as indexing
    )
    result = collection.query(
        query_texts=[question],  # Chroma embeds the question for us (step 7)
        n_results=min(top_k, collection.count()),
    )

    found = []
    for text, meta, distance in zip(
        result["documents"][0], result["metadatas"][0], result["distances"][0]
    ):
        found.append(
            RetrievedChunk(
                chunk_id=int(meta["chunk_id"]),
                page=int(meta["page"]),
                text=text,
                # cosine distance is 0 (same) .. 2 (opposite); 1 - distance
                # gives a similarity where higher means "more related".
                similarity=round(1 - distance, 3),
            )
        )
    return found


# ---------------------------------------------------------------------------
# STEP 9: Pass the context to the LLM
# ---------------------------------------------------------------------------
def build_prompt(question: str, chunks: list[RetrievedChunk]) -> list[dict]:
    """Build the chat messages: strict rules + the chunks + the question."""
    context = "\n\n".join(f"[Chunk #{c.chunk_id}, page {c.page}]\n{c.text}" for c in chunks)
    system = (
        "You answer questions using ONLY the document chunks provided. "
        "Do not use any outside knowledge. "
        "After each fact, cite the chunk it came from like [Chunk #3]. "
        f"If the chunks do not contain the answer, reply with exactly: {NOT_FOUND_TOKEN}"
    )
    user = f"Document chunks:\n\n{context}\n\nQuestion: {question}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def llm_settings(provider: str) -> tuple[str, str, str]:
    """
    Return (base_url, api_key, model) for the chosen LLM provider.
    Both OpenRouter and xAI (Grok) speak the OpenAI API format, so the same
    `openai` Python client works for either one.
    """
    if provider == "grok":
        return (
            "https://api.x.ai/v1",
            os.getenv("XAI_API_KEY", ""),
            os.getenv("GROK_MODEL", "grok-3-mini"),
        )
    return (
        "https://openrouter.ai/api/v1",
        os.getenv("OPENROUTER_API_KEY", ""),
        os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
    )


def ask_llm(messages: list[dict], provider: str) -> str:
    """Send the prompt to the LLM and return its text reply."""
    from openai import OpenAI

    base_url, api_key, model = llm_settings(provider)
    if not api_key:
        key_name = "XAI_API_KEY" if provider == "grok" else "OPENROUTER_API_KEY"
        raise RuntimeError(f"{key_name} is not set, so the LLM cannot be called.")
    client = OpenAI(base_url=base_url, api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0,  # 0 = stick to the facts, no creativity
    )
    return (response.choices[0].message.content or "").strip()


# ---------------------------------------------------------------------------
# STEPS 7-10 together
# ---------------------------------------------------------------------------
def answer_question(
    question: str,
    collection_name: str,
    embedding_provider: str,
    llm_provider: str,
    top_k: int,
    min_similarity: float,
) -> RagAnswer:
    """Run the whole ASK pipeline and return the answer plus its sources."""
    retrieved = retrieve(question, collection_name, embedding_provider, top_k)

    # Guard 1: keep only chunks that are similar enough to the question.
    used = [c for c in retrieved if c.similarity >= min_similarity]
    if not used:
        best = max((c.similarity for c in retrieved), default=0)
        return RagAnswer(
            ok=False,
            answer=(
                "Sorry, I couldn't find anything about this in the document. "
                f"The closest chunk only had a similarity of {best:.2f}, below the "
                f"threshold of {min_similarity:.2f}. Try rephrasing, or lower the "
                "threshold in the sidebar."
            ),
            retrieved=retrieved,
        )

    # Guard 2: the LLM itself says the chunks don't contain the answer.
    reply = ask_llm(build_prompt(question, used), llm_provider)
    if NOT_FOUND_TOKEN in reply:
        return RagAnswer(
            ok=False,
            answer=(
                "Sorry, the related chunks don't actually answer this question, "
                "so I won't guess. Try asking about something covered in the document."
            ),
            retrieved=retrieved,
            used=used,
        )
    return RagAnswer(ok=True, answer=reply, retrieved=retrieved, used=used)
