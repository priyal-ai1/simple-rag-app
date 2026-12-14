# 📚 Simple RAG Explainer

A beginner-friendly RAG (Retrieval-Augmented Generation) app built with
**Python + Streamlit + PyMuPDF + ChromaDB + OpenRouter/Grok**.

Upload a PDF, see exactly how it gets chopped into chunks, then ask questions.
The app answers **only from your document**, shows which chunks it used, and
shows an error when the document doesn't contain the answer.

## How it works (the 10 steps)

| Phase | Step | What happens | Where in the code |
|---|---|---|---|
| **INDEX** | 1 | Upload a PDF | `app.py` (file uploader) |
| | 2 | Extract text | `rag_core.extract_pages()` (PyMuPDF) |
| | 3 | Split into chunks | `rag_core.chunk_text()` / `chunk_pages()` |
| | 4 | Generate embeddings | `rag_core.get_embedding_function()` |
| | 5 | Store in ChromaDB | `rag_core.build_index()` |
| **ASK** | 6 | Accept a user query | `app.py` (text box) |
| | 7 | Generate query embedding | inside `rag_core.retrieve()` (same model as step 4) |
| | 8 | Retrieve relevant chunks | `rag_core.retrieve()` |
| | 9 | Pass context to the LLM | `rag_core.build_prompt()` + `ask_llm()` |
| | 10 | Answer with source references | `rag_core.answer_question()` |

> Use the **same embedding model** for the chunks and the question. Vectors
> from different models cannot be compared. The app enforces this for you.

### How "I don't know" works
The app refuses to guess in two ways:
1. **Similarity threshold:** every retrieved chunk gets a score from 0 to 1. If
   no chunk reaches the *Minimum similarity* set in the sidebar (default 0.30),
   the app shows an error and does not call the LLM at all.
2. **Strict prompt:** the LLM is told to use only the chunks and to reply
   `NOT_FOUND_IN_DOCUMENT` if they don't contain the answer. The app turns that
   into a friendly error message.

## Setup (VS Code, Windows/Mac/Linux)

1. Open this folder in VS Code and open a terminal (**Terminal → New Terminal**).
2. Create and activate a virtual environment (Python 3.10+):
   ```bash
   python -m venv .venv
   # Mac/Linux:
   source .venv/bin/activate
   # Windows:
   .venv\Scripts\activate
   ```
3. Install the libraries:
   ```bash
   pip install -r requirements.txt
   ```
4. Add your API key. Copy `.env.example` to a new file called `.env` and fill in
   **one** of these:
   - `OPENROUTER_API_KEY` from https://openrouter.ai/keys (default provider), or
   - `XAI_API_KEY` from https://console.x.ai (for Grok; pick "Grok (xAI)" in the sidebar).

   You can change the model names in `.env` too (`OPENROUTER_MODEL`, `GROK_MODEL`).
5. Run the app:
   ```bash
   streamlit run app.py
   ```
   Your browser opens at http://localhost:8501.

## Deploy online (Streamlit Community Cloud, free)
1. Go to https://share.streamlit.io and sign in with GitHub.
2. Click **Create app → Deploy a public app from GitHub**, pick this repo,
   branch `main`, main file `app.py`.
3. Open **Advanced settings → Secrets** and paste:
   ```toml
   OPENROUTER_API_KEY = "sk-or-..."
   # or for Grok:
   # XAI_API_KEY = "xai-..."
   ```
4. Click **Deploy**. You get a link like `https://<name>.streamlit.app`.

## Try it with the sample document
`sample_data/Wireshark_Essentials_ECCU_deck.pdf` is a PDF version of the
"Wireshark Essentials" ECCU deck. Upload it and try:
- *What is the TCP three-way handshake?*
- *Which display filter shows DNS traffic?*
- *What does Wireshark show for HTTPS traffic?*
- *What is a good chocolate cake recipe?* → should show the "not found" error

The original `.pptx` is there too; the app can read `.pptx` files directly.

## Sidebar settings to experiment with
- **Chunk size / overlap:** change them and watch the chunk list update.
- **Embedding model:** *Local MiniLM* is free and needs no key (downloads about
  80 MB the first time). *OpenRouter API* uses `openai/text-embedding-3-small`.
  Changing it re-indexes the document, because embeddings from different models
  can't be mixed.
- **Top-k:** how many chunks to retrieve.
- **Minimum similarity:** raise it to be stricter, lower it if good questions
  are being rejected. With the local model, related chunks usually score
  0.35 to 0.65 and unrelated ones below 0.2.

## Files
```
app.py            Streamlit screen (sidebar, upload, chunk viewer, Q&A)
rag_core.py       The RAG pipeline, step by step, heavily commented
requirements.txt  Python libraries
.env.example      Template for your API keys
sample_data/      Sample PDF (and the original .pptx)
chroma_db/        Created automatically; the vector database lives here
```
