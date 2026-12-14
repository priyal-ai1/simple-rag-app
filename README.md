# 📚 RAG Explainer

A beginner-friendly RAG (Retrieval-Augmented Generation) app. Open it, and a
sample document is already loaded: you can see how it was cut into chunks,
change the chunk size and overlap, and ask questions. Answers come **only from
the document**, show which chunks they came from, and when the document doesn't
cover a question, the app says "not found" instead of guessing.

**It works with no API key.** Add an OpenRouter key to switch on AI mode.

| | Local mode (default, no key) | AI mode (`OPENROUTER_API_KEY` set) |
|---|---|---|
| Embeddings (steps 4 and 7) | TF-IDF word vectors, computed in Python | OpenRouter `openai/text-embedding-3-small` |
| Answer (step 9) | Best-matching sentences quoted from the chunks | An LLM writes it from the chunks only |
| "Not found" | Similarity threshold + no matching sentence | Similarity threshold + LLM says `NOT_FOUND_IN_DOCUMENT` |

If a key is missing, rejected or the service is down, the app falls back to
local mode and tells the visitor in plain words. It never shows raw errors.
Open `/api/health` on your site to see which mode is active and whether each
key works (the keys themselves are never shown).

## The 10 steps

| Phase | Step | What happens | Where in the code |
|---|---|---|---|
| **INDEX** | 1 | Upload a PDF | `web/index.html` |
| | 2 | Extract text (PyMuPDF), drop page numbers and repeated footers, re-join wrapped lines | `rag_web.extract_pages()` |
| | 3 | Split into chunks with overlap | `rag_web.chunk_text()` |
| | 4 | Generate embeddings | `rag_web.embed_texts()` or `rag_web.local_vector()` |
| | 5 | Store the vectors | in the browser tab (our vector store) |
| **ASK** | 6 | Accept a question | `web/index.html` |
| | 7 | Embed the question with the **same** model | `/api/embed-query` |
| | 8 | Retrieve the most similar chunks (cosine similarity) | `cosine()` in `web/index.html` |
| | 9 | Write the answer from those chunks only | `/api/answer` |
| | 10 | Show the answer with source chunks | `web/index.html` |

## The sample document

`sample_data/the_hive_handbook.pdf` is **The Hive Handbook**, a 10-page guide
to honeybees written for this demo (queen, workers and drones, the waggle
dance, how honey is made, winter survival, bees and people). Rebuild it with
`python tools/make_sample_pdf.py`. Good questions to try:

- How does the waggle dance show direction?
- How many eggs can a queen lay in a day?
- Why is honeycomb made of hexagons?
- Who won the 2018 FIFA World Cup? → "not found", because it isn't in the document

## 🚀 Deploy on Vercel

1. Import the repo at https://vercel.com/new. Leave the settings as they are
   (`vercel.json` selects FastAPI).
2. Click **Deploy**. The site works straight away in local mode.

### Turn on AI mode (optional)

1. Get a key at https://openrouter.ai/keys.
2. In Vercel: your project → **Settings** → **Environment Variables**.
3. Add `OPENROUTER_API_KEY` = your key. Tick **Production** (and Preview). Save.
4. **Deployments** → ⋯ on the latest deployment → **Redeploy**. Environment
   variables only apply to new deployments.
5. Open `https://<your-site>/api/health`. You should see `"openrouter_key": "valid"`.

`XAI_API_KEY` (Grok) is also accepted for writing answers; search then stays
local. Leading or trailing spaces and quotes around a pasted key are ignored.
Never commit a key to the repo.

## 💻 Run on your computer

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt uvicorn
cp .env.example .env               # optional: add OPENROUTER_API_KEY for AI mode
uvicorn app:app --reload
```
Open http://localhost:8000

## Streamlit + ChromaDB version

`streamlit_app/` has the same pipeline as a Streamlit app with ChromaDB as the
vector store (Vercel can't run Streamlit, so it's not deployed there):

```bash
pip install -r streamlit_app/requirements.txt
streamlit run streamlit_app/app.py
```

## Files
```
app.py               FastAPI server (Vercel entry point)
rag_web.py           The RAG pipeline, step by step, heavily commented
web/index.html       The page: hero, 3-step flow, pipeline, chat, chunk viewer
requirements.txt     Python libraries for the web version
vercel.json          Vercel settings (FastAPI preset, 60 s limit)
sample_data/         The Hive Handbook (sample PDF)
tools/               Script that builds the sample PDF
streamlit_app/       Streamlit + ChromaDB version
.env.example         Template for API keys (local use)
```
