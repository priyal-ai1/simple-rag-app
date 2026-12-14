"""
app.py - the Streamlit web page for the simple RAG app.

Run it with:   streamlit run app.py

This file only deals with the screen: sidebar settings, the upload box, the
chunk viewer and the question box. All the RAG logic is in rag_core.py.
"""

import os

import streamlit as st
from dotenv import load_dotenv

import rag_core

# Load API keys from a .env file (if there is one) into environment variables.
load_dotenv()

# When deployed on Streamlit Community Cloud, keys live in "Secrets" instead of
# a .env file. Copy them into environment variables so rag_core can read them.
try:
    for _key, _value in st.secrets.items():
        if isinstance(_value, str):
            os.environ.setdefault(_key, _value)
except Exception:
    pass  # no secrets file locally, which is fine

st.set_page_config(page_title="Simple RAG Explainer", page_icon="📚", layout="wide")

# ---------------------------------------------------------------------------
# Sidebar: every setting you can play with
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ Settings")

    st.subheader("1. Chunking")
    chunk_size = st.slider(
        "Chunk size (characters)", min_value=100, max_value=2000, value=500, step=50,
        help="How many characters go into each chunk. Small chunks are precise but "
        "may lose context. Large chunks keep context but are less focused.",
    )
    chunk_overlap = st.slider(
        "Chunk overlap (characters)", min_value=0, max_value=chunk_size - 50,
        value=min(100, chunk_size - 50), step=10,
        help="How many characters are repeated between neighbouring chunks, so a "
        "sentence cut at a boundary still appears whole in one of them.",
    )

    st.subheader("2. Embedding model")
    embedding_provider = st.radio(
        "Turns text into numbers (vectors)",
        options=["local", "openrouter"],
        format_func=lambda p: "Local MiniLM (free, no key)" if p == "local" else "OpenRouter API",
        help="The SAME model is used for the chunks and for your question. "
        "Vectors from different models cannot be compared.",
    )

    st.subheader("3. Retrieval")
    top_k = st.slider("Chunks to retrieve (top-k)", 1, 10, 4,
                      help="How many of the most similar chunks to look at.")
    min_similarity = st.slider(
        "Minimum similarity", 0.0, 1.0, 0.30, 0.05,
        help="Chunks below this score are treated as 'not relevant'. If no chunk "
        "passes, the app shows an error instead of guessing.",
    )

    st.subheader("4. LLM (writes the answer)")
    llm_provider = st.radio(
        "Provider", options=["openrouter", "grok"],
        format_func=lambda p: "OpenRouter" if p == "openrouter" else "Grok (xAI)",
    )
    _, key, model = rag_core.llm_settings(llm_provider)
    if key:
        st.success(f"API key found. Model: `{model}`")
    else:
        key_name = "XAI_API_KEY" if llm_provider == "grok" else "OPENROUTER_API_KEY"
        st.error(f"`{key_name}` is not set. Add it to your .env file (see README).")

# ---------------------------------------------------------------------------
# Page header + a short explanation of what RAG is
# ---------------------------------------------------------------------------
st.title("📚 Simple RAG Explainer")
st.markdown(
    "**RAG = Retrieval-Augmented Generation.** Instead of letting an AI answer from "
    "memory, we first **find the relevant pieces of your document**, then ask the AI "
    "to answer **only from those pieces**. It works in two phases:"
)
col_a, col_b = st.columns(2)
col_a.info(
    "**INDEX** (once, when you upload)\n\n"
    "1. Upload a PDF → 2. Extract text → 3. Split into chunks → "
    "4. Generate embeddings → 5. Store in ChromaDB"
)
col_b.info(
    "**ASK** (for every question)\n\n"
    "6. Accept a question → 7. Embed the question → 8. Retrieve similar chunks → "
    "9. Pass them to the LLM → 10. Answer with source references"
)

# ---------------------------------------------------------------------------
# INDEX phase
# ---------------------------------------------------------------------------
st.header("Phase 1: INDEX your document")
uploaded = st.file_uploader("**Step 1.** Upload a PDF (a .pptx also works)", type=["pdf", "pptx"])

if uploaded is None:
    st.caption("No file yet. Try the sample PDF in the `sample_data` folder.")
    st.stop()

file_bytes = uploaded.getvalue()
collection_name = rag_core.collection_name_for(file_bytes, chunk_size, chunk_overlap, embedding_provider)

# Only re-index when the file or a chunking/embedding setting changed.
if st.session_state.get("collection_name") != collection_name:
    try:
        with st.status("Indexing your document...", expanded=True) as status:
            st.write("**Step 2.** Extracting text with PyMuPDF...")
            pages = rag_core.extract_pages(file_bytes, uploaded.name)
            if not pages:
                status.update(label="No text found", state="error")
                st.error("This file has no selectable text (it may be scanned images).")
                st.stop()
            st.write(f"Found text on {len(pages)} pages.")

            st.write(f"**Step 3.** Splitting into chunks of {chunk_size} chars "
                     f"with {chunk_overlap} chars overlap...")
            chunks = rag_core.chunk_pages(pages, chunk_size, chunk_overlap)
            st.write(f"Created {len(chunks)} chunks.")

            st.write("**Step 4 + 5.** Generating embeddings and storing them in ChromaDB "
                     "(the first run downloads the local model, so it can take a minute)...")
            rag_core.build_index(chunks, collection_name, embedding_provider)
            status.update(label=f"Indexed {len(chunks)} chunks ✅", state="complete", expanded=False)
    except Exception as err:  # show a friendly message instead of a crash
        st.error(f"Indexing failed: {err}")
        st.stop()

    st.session_state.collection_name = collection_name
    st.session_state.pages = pages
    st.session_state.chunks = chunks

pages = st.session_state.pages
chunks = st.session_state.chunks

# Quick numbers about the document
m1, m2, m3 = st.columns(3)
m1.metric("Pages with text", len(pages))
m2.metric("Chunks", len(chunks))
m3.metric("Avg chunk length", f"{sum(len(c.text) for c in chunks) // max(len(chunks), 1)} chars")

# The chunk viewer
with st.expander(f"🔍 See all {len(chunks)} chunks (what the AI can search through)", expanded=True):
    st.caption(
        "Each chunk is stored in ChromaDB with its embedding. Change the chunk size or "
        "overlap in the sidebar and watch these change. Overlapping text is repeated "
        "at the start of the next chunk."
    )
    for c in chunks:
        st.markdown(f"**Chunk #{c.chunk_id}** · page {c.page} · {len(c.text)} chars")
        st.text(c.text)
        st.divider()

# ---------------------------------------------------------------------------
# ASK phase
# ---------------------------------------------------------------------------
st.header("Phase 2: ASK a question")
question = st.text_input("**Step 6.** Type your question about the document")

if not question:
    st.stop()

with st.spinner("Steps 7-9: embedding your question, finding chunks, asking the LLM..."):
    try:
        result = rag_core.answer_question(
            question=question,
            collection_name=st.session_state.collection_name,
            embedding_provider=embedding_provider,
            llm_provider=llm_provider,
            top_k=top_k,
            min_similarity=min_similarity,
        )
    except Exception as err:
        st.error(f"Something went wrong: {err}")
        st.stop()

# STEP 10: the answer (or the error)
st.subheader("Step 10. Answer")
if result.ok:
    st.success(result.answer)
    pages_used = sorted({c.page for c in result.used})
    st.caption(
        "Sources: " + ", ".join(f"Chunk #{c.chunk_id}" for c in result.used)
        + " · pages " + ", ".join(map(str, pages_used))
    )
else:
    st.error(result.answer)

# Show what retrieval found, so you can see WHY the answer is what it is.
st.subheader("Step 8. Chunks retrieved for this question")
st.caption(
    f"Similarity goes from 0 (unrelated) to 1 (same meaning). Only chunks with a score "
    f"of at least **{min_similarity:.2f}** were sent to the LLM."
)
for c in result.retrieved:
    passed = c.similarity >= min_similarity
    label = "✅ sent to LLM" if passed else "❌ below threshold"
    with st.expander(f"Chunk #{c.chunk_id} · page {c.page} · similarity {c.similarity:.3f} · {label}",
                     expanded=passed):
        st.progress(max(0.0, min(1.0, c.similarity)))
        st.text(c.text)
