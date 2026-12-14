"""
rag_web.py - the RAG pipeline for the Vercel (web) version of the app.

Vercel runs Python as short-lived "serverless functions": each request starts,
does its job and stops. Nothing stays in memory between requests and there is
no disk to keep a database on. So this version differs from the Streamlit one
(streamlit_app/):

  * The "vector store" lives in your browser: after indexing, the chunks and
    their vectors are sent to the page, and the page searches them. It does the
    same job ChromaDB does in the Streamlit version (step 5 and step 8).
  * It runs in one of two modes, picked automatically:
      - AI mode (OPENROUTER_API_KEY is set): OpenRouter embeddings + an LLM
        writes the answer.
      - Local mode (no key needed): TF-IDF vectors computed right here in
        Python, and the answer is made of the best-matching sentences quoted
        from the chunks. Nothing is invented, so it still answers ONLY from
        the document.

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
import re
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
        next_start = max(end - overlap, start + 1)  # step back to create the overlap
        # Don't start the next chunk in the middle of a word.
        while 0 < next_start < end and not text[next_start - 1].isspace():
            next_start += 1
        start = next_start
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
# ---------------------------------------------------------------------------
# API keys: read them forgivingly and check that they actually work
# ---------------------------------------------------------------------------
def _env_key(*names: str) -> str:
    """
    First non-empty env var among `names`. Strips spaces and quotes, the most
    common copy-paste mistakes when pasting a key into Vercel.
    """
    for name in names:
        value = (os.getenv(name) or "").strip().strip('"').strip("'").strip()
        if value:
            return value
    return ""


def openrouter_key() -> str:
    return _env_key("OPENROUTER_API_KEY", "OPENROUTER_KEY")


def xai_key() -> str:
    return _env_key("XAI_API_KEY", "GROK_API_KEY")


_key_cache: dict[str, tuple[float, str]] = {}


def key_status(provider: str) -> str:
    """
    "missing", "valid", "invalid" (the provider rejected it) or "unreachable"
    (we couldn't check, so we'll still try it). Cached for 10 minutes.
    """
    import time
    import urllib.error
    import urllib.request

    key = openrouter_key() if provider == "openrouter" else xai_key()
    if not key:
        return "missing"
    cache_key = f"{provider}:{hash(key)}"
    cached = _key_cache.get(cache_key)
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    url = "https://openrouter.ai/api/v1/key" if provider == "openrouter" else "https://api.x.ai/v1/api-key"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "User-Agent": "rag-explainer"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            result = "valid" if response.status == 200 else "unreachable"
    except urllib.error.HTTPError as err:
        result = "invalid" if err.code in (401, 403) else "unreachable"
    except Exception:
        result = "unreachable"
    _key_cache[cache_key] = (time.time(), result)
    return result


def usable(provider: str) -> bool:
    return key_status(provider) in ("valid", "unreachable")


def embedding_model() -> str:
    return os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small")


def _openrouter_client():
    from openai import OpenAI

    key = openrouter_key()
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
# STEP 4 + 7, local mode: TF-IDF vectors (no API key, no big libraries)
# ---------------------------------------------------------------------------
# TF-IDF is a classic way to turn text into a vector. Every distinct word in
# the document gets one slot in the vector. A word's weight is high when it
# appears often in this chunk (TF, term frequency) but rarely in the other
# chunks (IDF, inverse document frequency). So "waggle" counts a lot and
# "the" counts for nothing. It matches words rather than meaning, which makes
# it less clever than an embedding model, but it's free and instant.

STOPWORDS = set("""a about above after again against all also am an and any are as at be because been before
being below between both but by can could did do does doing down during each few for from further had has
have having he her here hers herself him himself his how i if in into is it its itself just me more most my
myself no nor not now of off on once only or other our ours ourselves out over own same she should so some
such than that the their theirs them themselves then there these they this those through to too under until
up very was we were what when where which while who whom why will with would you your yours yourself
yourselves tell explain describe please much many does use used happen happens""".split())


def tokenize(text: str) -> list[str]:
    """Lowercase words without stopwords, with a very light plural stemmer."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"  # colonies -> colony
        elif len(w) > 5 and w.endswith("ens"):
            w = w[:-3]  # threatens -> threat
        elif len(w) > 4 and re.search(r"(x|z|ch|sh)es$", w):
            w = w[:-2]  # boxes -> box
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]  # drones -> drone
        if len(w) > 5 and w.endswith("ing"):
            w = w[:-3]  # swarming -> swarm
        out.append(w)
    return out


def build_local_model(texts: list[str]) -> dict:
    """Learn the vocabulary and IDF weights from the chunks (the 'model')."""
    docs = [set(tokenize(t)) for t in texts]
    vocab = sorted(set().union(*docs)) if docs else []
    n = len(texts)
    idf = [round(math.log((1 + n) / (1 + sum(term in d for d in docs))) + 1, 4) for term in vocab]
    return {"type": "tfidf", "vocab": vocab, "idf": idf}


def local_vector(text: str, model: dict, is_query: bool = False) -> dict[str, float]:
    """
    TF-IDF vector of `text`, stored sparsely as {slot: weight} because most
    slots are 0. It is scaled to length 1, so cosine similarity = dot product.

    For a question, words the document never uses (like "FIFA" or "cheetah")
    still count toward the vector's length. They have no slot to match, so a
    question that is mostly about other things gets a low similarity, even if
    one common word like "world" happens to match.
    """
    index = {term: i for i, term in enumerate(model["vocab"])}
    counts: dict[int, int] = {}
    unknown: dict[str, int] = {}
    for term in tokenize(text):
        if term in index:
            counts[index[term]] = counts.get(index[term], 0) + 1
        elif is_query:
            unknown[term] = unknown.get(term, 0) + 1
    weights = {i: (1 + math.log(c)) * model["idf"][i] for i, c in counts.items()}
    rare_idf = max(model["idf"], default=1.0)  # an unseen word is as rare as it gets
    unknown_weights = [(1 + math.log(c)) * rare_idf for c in unknown.values()]
    norm = math.sqrt(sum(w * w for w in weights.values()) + sum(w * w for w in unknown_weights)) or 1.0
    return {str(i): round(w / norm, 5) for i, w in weights.items()}


# ---------------------------------------------------------------------------
# STEP 9-10, local mode: build the answer from quoted sentences
# ---------------------------------------------------------------------------
def split_sentences(text: str) -> list[str]:
    """
    Split chunk text into sentences. PDF text has line breaks in the middle of
    sentences (wrapped lines) and short lines that are headings. Long lines
    without end punctuation are joined to the next line; short ones are kept
    apart as headings.
    """
    merged, current = [], ""
    for line in text.splitlines():
        line = line.strip().lstrip("•").strip()
        if not line:
            continue
        if not current and len(line) < 60 and not re.search(r"[.!?:]$", line):
            continue  # a heading or a table label on its own, not a sentence
        current = f"{current} {line}".strip()
        if re.search(r"[.!?:]$", line) or len(line) < 60:
            merged.append(current)
            current = ""
    if current:
        merged.append(current)
    sentences = []
    for block in merged:
        sentences += [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'(])", block) if x.strip()]
    return sentences


def extractive_answer(question: str, chunks: list[dict], model: dict | None = None,
                      max_sentences: int = 3) -> str | None:
    """
    Local mode's "LLM": pick the sentences from the retrieved chunks that share
    the most (and the rarest) words with the question, and quote them with
    their chunk number. Returns None when no sentence is a good match, which
    the app shows as "not found".
    """
    q_terms = set(tokenize(question))
    if not q_terms:
        return None
    sentences = [(rank, chunk["chunk_id"], sent)
                 for rank, chunk in enumerate(chunks)
                 for sent in split_sentences(chunk["text"]) if len(sent) >= 25]
    if not sentences:
        return None
    # Rarer words are more telling. Use the whole document's IDF when we have
    # it (local mode), otherwise how rare the word is among these sentences.
    term_sets = [set(tokenize(s)) for _, _, s in sentences]
    if model:
        doc_idf = dict(zip(model["vocab"], model["idf"]))
        weight = {t: doc_idf.get(t, 1.0) for t in q_terms}
    else:
        df = {t: sum(t in ts for ts in term_sets) for t in q_terms}
        weight = {t: math.log((1 + len(sentences)) / (1 + df[t])) + 1 for t in q_terms}
    wants_number = bool(re.match(r"\s*(how (many|much|long|far|fast|old|big)|when|what (year|percentage))", question.lower()))

    scored = []
    for (rank, chunk_id, sent), terms in zip(sentences, term_sets):
        shared = q_terms & terms
        if not shared:
            continue
        score = sum(weight[t] for t in shared) / (len(terms) ** 0.25)
        if wants_number and re.search(r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twelve|hundred|thousand|million)\b", sent, re.I):
            score *= 1.3
        score *= 1 - 0.05 * rank  # small preference for the best-ranked chunk
        scored.append((score, rank, sent, chunk_id))
    if not scored:
        return None
    scored.sort(reverse=True)
    top_score = scored[0][0]
    picked, seen = [], set()
    for score, rank, sent, chunk_id in scored:
        if score < 0.5 * top_score or len(picked) == max_sentences:
            break
        if sent not in seen:
            seen.add(sent)
            picked.append((rank, chunk_id, sent))
    return "\n".join(f"“{sent}” [Chunk #{chunk_id}]" for _, chunk_id, sent in picked)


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
        return "https://api.x.ai/v1", xai_key(), os.getenv("GROK_MODEL", "grok-3-mini")
    return OPENROUTER_BASE_URL, openrouter_key(), os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")


def has_llm_key(provider: str) -> bool:
    return provider in ("openrouter", "grok") and usable(provider)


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
