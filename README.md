# 📚 Simple RAG Explainer

A beginner-friendly RAG (Retrieval-Augmented Generation) app. Upload a PDF, see
exactly how it gets chopped into chunks, then ask questions. The app answers
**only from your document**, shows which chunks it used and how similar they
were, and shows an error when the document doesn't contain the answer.

There are two versions of the same app in this repo:

| | **Web version** (root folder) | **Streamlit version** (`streamlit_app/`) |
|---|---|---|
| Runs on | **Vercel**, or your computer | Your computer, or Streamlit Community Cloud |
| UI | HTML page + FastAPI (Python) | Streamlit |
| Embeddings | OpenRouter API (`openai/text-embedding-3-small`) | Local MiniLM (free) or OpenRouter |
| Vector store | In the browser tab (Vercel can't keep a database running) | ChromaDB |
| Key files | `app.py`, `rag_web.py`, `web/index.html` | `streamlit_app/app.py`, `streamlit_app/rag_core.py` |

## How it works (the 10 steps)

| Phase | Step | What happens | Web version | Streamlit version |
|---|---|---|---|---|
| **INDEX** | 1 | Upload a PDF | `web/index.html` | `app.py` |
| | 2 | Extract text (PyMuPDF), drop page numbers and repeated footers | `rag_web.extract_pages()` | `rag_core.extract_pages()` |
| | 3 | Split into chunks | `rag_web.chunk_text()` | `rag_core.chunk_text()` |
| | 4 | Generate embeddings | `rag_web.embed_texts()` | `rag_core.get_embedding_function()` |
| | 5 | Store the vectors | browser memory | ChromaDB |
| **ASK** | 6 | Accept a user query | `web/index.html` | `app.py` |
| | 7 | Query embedding (same model!) | `/api/embed-query` | inside `rag_core.retrieve()` |
| | 8 | Retrieve relevant chunks | `cosine()` in `web/index.html` | `rag_core.retrieve()` |
| | 9 | Pass context to the LLM | `/api/answer` → `rag_web.ask_llm()` | `rag_core.ask_llm()` |
| | 10 | Answer with source references | page shows answer + chunks | `rag_core.answer_question()` |

> Use the **same embedding model** for the chunks and the question. Vectors
> from different models cannot be compared.

### How "I don't know" works
1. **Similarity threshold:** each retrieved chunk gets a score from 0 to 1. If
   none reaches the *Minimum similarity* slider, the app shows an error and
   does not call the LLM at all.
2. **Strict prompt:** the LLM must use only the chunks and reply
   `NOT_FOUND_IN_DOCUMENT` if they don't hold the answer. The app turns that
   into a friendly error.

---

## 🚀 Deploy the web version on Vercel

1. Go to https://vercel.com/new and sign in with GitHub.
2. **Import** the `simple-rag-app` repository. Leave the settings as they are
   (Vercel detects the FastAPI app in `app.py`).
3. Open **Environment Variables** and add:
   - `OPENROUTER_API_KEY` = your key from https://openrouter.ai/keys (required)
   - `XAI_API_KEY` = your Grok key (optional, only if you want Grok answers)
4. Click **Deploy**. Your link looks like `https://simple-rag-app-xxxx.vercel.app`.

If you add or change a key later, go to **Deployments → ⋯ → Redeploy** so the
app picks it up. Uploads are limited to about 4 MB on Vercel.

## 💻 Run the web version on your computer

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt uvicorn
cp .env.example .env               # then put your OPENROUTER_API_KEY in .env
uvicorn app:app --reload
```
Open http://localhost:8000

## 💻 Run the Streamlit version on your computer

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r streamlit_app/requirements.txt
cp .env.example .env               # put OPENROUTER_API_KEY or XAI_API_KEY in .env
streamlit run streamlit_app/app.py
```
Open http://localhost:8501. The default "Local MiniLM" embeddings are free and
need no key (about 80 MB is downloaded the first time).

To host it on Streamlit Community Cloud instead: https://share.streamlit.io →
Create app → this repo, main file `streamlit_app/app.py` → Advanced settings →
Secrets: `OPENROUTER_API_KEY = "sk-or-..."` → Deploy.

---

## Try it with the sample document
`sample_data/Wireshark_Essentials_ECCU_deck.pdf` is a PDF version of the
"Wireshark Essentials" ECCU deck. The web version **loads it automatically**,
so visitors can start asking right away, with clickable example questions.
Visitors can still upload their own PDF with **Use your own PDF**. Try:
- *What is the TCP three-way handshake?*
- *Which display filter shows DNS traffic?*
- *What does Wireshark show for HTTPS traffic?*
- *What is a good chocolate cake recipe?* → should show the "not found" error

## Settings to experiment with
- **Chunk size / overlap:** change them and re-index to watch the chunks change.
- **Top-k:** how many chunks to retrieve.
- **Minimum similarity:** raise it to be stricter, lower it if good questions
  get rejected. Scores depend on the embedding model, so tune it once with a
  few real questions.

## Files
```
app.py               Web version: FastAPI server (Vercel entry point)
rag_web.py           Web version: the RAG pipeline, step by step
web/index.html       Web version: the page (settings, chunk viewer, Q&A)
requirements.txt     Web version: Python libraries
vercel.json          Vercel settings (60 s time limit)
streamlit_app/       Streamlit + ChromaDB version
sample_data/         Sample PDF (and the original .pptx)
.env.example         Template for your API keys
```
