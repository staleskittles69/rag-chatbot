# DocChat — Local RAG Chatbot

DocChat is a Flask web app that runs on your own computer. You upload PDF and Word (DOCX) files, ask questions about them in a chat window, and a small language model running locally in [Ollama](https://ollama.com) answers. Each answer lists the file and page it came from.

Nothing leaves your machine. Documents, text extraction, embeddings, the vector index, the database and the language model all run locally. No hosted AI API is called. The only network download is the embedding model, fetched once from Hugging Face on first use.

---

## Contents

- [What it does](#what-it-does)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [How a question gets answered](#how-a-question-gets-answered)
- [Project structure](#project-structure)
- [Installation (Windows)](#installation-windows)
- [Configuration reference](#configuration-reference)
- [Using the app](#using-the-app)
- [Data storage and database schema](#data-storage-and-database-schema)
- [HTTP routes](#http-routes)
- [Security measures](#security-measures)
- [Frontend](#frontend)
- [Recovery and maintenance](#recovery-and-maintenance)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

---

## What it does

- **Accounts.** Register, log in and log out. Every user has their own documents, search index and conversations, and can only see their own.
- **Upload PDF and DOCX files.** Extension, file signature and size are checked, and files are saved under random names.
- **Text extraction.** PDFs are read page by page. Scanned pages with little or no embedded text are run through **Tesseract OCR**. DOCX files are read in document order, including tables.
- **Indexing.** Text is split into overlapping chunks, turned into vectors with **Sentence Transformers**, and stored in a **FAISS** index (one per user).
- **Choice of model.** A dropdown offers **Gemma 3 1B**, **Qwen 2.5 1.5B** and **SmolLM2 1.7B** by default, and shows whether each one is installed in Ollama.
- **Grounded answers.** The model is told to answer only from the retrieved passages and to say so when they don't contain the answer. If nothing relevant is found, the app replies without calling the model at all.
- **Citations.** Every answer lists its sources as `[n] filename  p. N`. Click a source to see the matching excerpt.
- **Saved conversations.** Start a new conversation or reopen an old one. Follow-up questions ("what about the second one?") use recent history.

---

## Technology stack

### Languages

| Language | Used for |
|---|---|
| **Python 3.12** | The whole backend: web server, document processing, retrieval and model calls |
| **HTML + Jinja2** | Server-rendered page templates (`app/templates/`) |
| **CSS** | All styling, in one hand-written file (`app/static/style.css`) |
| **JavaScript (vanilla, no framework)** | Chat page behaviour (`app/static/chat.js`) and the upload status poller |
| **SQL (SQLite dialect)** | Database schema and queries (`app/db.py` and the route modules) |

### Backend and web

| Technology | Version | Role in this project |
|---|---|---|
| [Flask](https://flask.palletsprojects.com/) | 3.1.3 | Web framework. Uses an application factory (`create_app`) and three blueprints: `auth`, `documents` and `chat`. |
| [Werkzeug](https://werkzeug.palletsprojects.com/) | 3.1.9 | Flask's HTTP layer. Also hashes passwords (`generate_password_hash`, scrypt by default) and serves the app in development. |
| [Jinja2](https://jinja.palletsprojects.com/) | (installed with Flask) | HTML templating with automatic escaping. |
| [Flask-Login](https://flask-login.readthedocs.io/) | 0.6.3 | Session-based login: `login_required`, `current_user`, the user loader. |
| [Flask-WTF](https://flask-wtf.readthedocs.io/) | 1.3.0 | CSRF protection for every form and for the JSON chat API (`X-CSRFToken` header). |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | 1.2.4 | Loads settings from a `.env` file in the project root. |
| [Requests](https://requests.readthedocs.io/) | 2.34.2 | HTTP client for the Ollama REST API. |
| Python `threading` + `queue` | stdlib | A single background worker thread that processes uploads one at a time. |

### Document processing

| Technology | Version | Role |
|---|---|---|
| [PyMuPDF](https://pymupdf.readthedocs.io/) (`pymupdf`) | 2.2 | Opens PDFs, extracts text per page, and renders pages to images for OCR. |
| [python-docx](https://python-docx.readthedocs.io/) | 1.2.0 | Reads DOCX paragraphs and tables in document order. |
| [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) | external program | Reads text from scanned PDF pages. Optional: only needed for scanned PDFs. |
| [pytesseract](https://github.com/madmaze/pytesseract) | 0.3.13 | Python wrapper that calls the Tesseract program. |
| [Pillow](https://python-pillow.org/) | 13.0.0 | Converts PyMuPDF page images into the format pytesseract expects. |

### AI, embeddings and search

| Technology | Version | Role |
|---|---|---|
| [Sentence Transformers](https://www.sbert.net/) | 6.3.0 | Turns text chunks and questions into embedding vectors. |
| [`all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | default model | The embedding model: 384-dimensional vectors, about 90 MB, runs well on CPU. |
| [PyTorch](https://pytorch.org/) (CPU build) | 2.15.0 | The deep-learning runtime Sentence Transformers runs on. The CPU build avoids a ~2.5 GB CUDA download. |
| [FAISS](https://github.com/facebookresearch/faiss) (`faiss-cpu`) | 1.16.0 | Vector similarity search. Each user gets an `IndexIDMap2(IndexFlatIP)`: exact inner-product search over normalised vectors, which equals cosine similarity. |
| [NumPy](https://numpy.org/) | 2.5.5 | Vector arrays passed between Sentence Transformers and FAISS. |
| [Ollama](https://ollama.com/) | external program | Runs the language models locally and exposes them over HTTP at `http://127.0.0.1:11434`. The app uses `/api/tags` (list models) and `/api/chat` (get an answer). |
| Gemma 3 1B, Qwen 2.5 1.5B, SmolLM2 1.7B | Ollama tags `gemma3:1b`, `qwen2.5:1.5b`, `smollm2:1.7b` | The selectable answer models. Any other Ollama model can be added through `OLLAMA_MODELS`. |

### Storage

| Technology | Role |
|---|---|
| [SQLite](https://www.sqlite.org/) (Python `sqlite3`) | The single source of truth: users, documents, chunk text with page numbers, conversations and messages. Runs in WAL mode so the background worker can write while web requests read. |
| FAISS index files | One `.faiss` file per user. These can always be rebuilt from SQLite. |
| Local filesystem | Uploaded files, stored under random UUID names. |

### Frontend

| Technology | Role |
|---|---|
| Server-rendered Jinja2 pages | Login, register, documents and chat pages. |
| Vanilla JavaScript + `fetch` | Sends questions to `POST /api/chat` and renders answers and sources without reloading the page. |
| Plain CSS with custom properties | Light and dark themes (`prefers-color-scheme`), a responsive layout below 760px and reduced-motion support. No CSS framework. |
| Inline [Lucide](https://lucide.dev/) SVG icons | The few icons used (new conversation, sidebar toggle, source chevron). |
| System fonts | Segoe UI Variable / SF for text, Cascadia Mono / Consolas for numbers and page tags. Nothing is loaded from the internet. |

---

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI[Jinja2 pages<br/>+ chat.js]
    end

    subgraph Flask["Flask app (run.py)"]
        AUTH[auth blueprint<br/>Flask-Login]
        DOCS[documents blueprint<br/>upload, delete, reprocess]
        CHAT[chat blueprint<br/>/api/chat]
        RAG[rag.py<br/>retrieve + prompt]
        LLM[llm.py<br/>Ollama client]
        WORKER[processing.py<br/>background worker thread]
        EXT[extraction.py<br/>PyMuPDF / python-docx / Tesseract]
        CHUNK[chunking.py]
        EMB[embeddings.py<br/>Sentence Transformers]
        VS[vectorstore.py<br/>FAISS per user]
    end

    DB[(SQLite<br/>storage/app.db)]
    FILES[(storage/uploads)]
    IDX[(storage/indexes<br/>user_N.faiss)]
    OLLAMA[Ollama server<br/>:11434]

    UI --> AUTH & DOCS & CHAT
    DOCS --> FILES
    DOCS -- enqueue --> WORKER
    WORKER --> EXT --> CHUNK --> EMB --> VS
    VS --> IDX
    VS --> DB
    CHAT --> RAG --> VS
    RAG --> LLM --> OLLAMA
    AUTH & DOCS & CHAT --> DB
```

There are two paths through the app:

1. **Ingestion** runs in the background. Upload → extract → chunk → embed → index.
2. **Question answering** runs in the request. Embed question → search the user's index → build prompt → Ollama → save and return the answer with sources.

### Upload to "ready"

1. **Validate** (`documents.py`). Only `.pdf` and `.docx` are accepted. Empty files and files over `MAX_UPLOAD_MB` are rejected. The file signature is checked: PDFs must contain `%PDF-` in their first 1 KB, and DOCX files must be ZIP archives containing `word/document.xml`. The file is saved as `uploads/<user_id>/<uuid>.<ext>` and a `documents` row is created with status `pending`.
2. **Queue** (`processing.py`). The document ID goes onto an in-memory queue. One daemon thread, `doc-processor`, works through it one document at a time so large OCR jobs don't compete for CPU or block web requests. On startup, documents left `pending` or `processing` by a previous run are queued again.
3. **Extract** (`extraction.py`).
   - **PDF:** PyMuPDF reads each page's text. Pages with fewer than `OCR_MIN_CHARS` characters are treated as scanned: they are rendered at `OCR_DPI` and passed to Tesseract in the `OCR_LANG` language. The longer of the OCR text and the embedded text is kept. Password-protected, empty and corrupt PDFs fail with a clear message.
   - **DOCX:** python-docx walks paragraphs and tables in document order. Table rows become `cell | cell | cell`, with repeated merged cells removed.
   - Whitespace is cleaned up and null bytes are removed.
4. **Chunk** (`chunking.py`). Each page (or the whole DOCX) is split into windows of about `CHUNK_SIZE` characters with `CHUNK_OVERLAP` overlap. The splitter prefers to cut at a paragraph, line, sentence or word boundary in the last 30% of each window. **Chunks never cross a page boundary**, so every chunk's page number is exact.
5. **Embed** (`embeddings.py`). Chunks are encoded in batches of 32 with Sentence Transformers and L2-normalised to `float32`. The model is loaded lazily on first use and shared across threads behind a lock.
6. **Index** (`vectorstore.py`). Chunk rows are inserted into SQLite, and their vectors are added to the user's FAISS index with **the SQLite `chunks.id` as the FAISS vector ID**. The index is saved atomically (write to a temp file, then rename). The document becomes `ready`, or `failed` with a reason. Non-fatal problems, such as some pages not being OCR'd, are stored as a `warning`.

The Documents page polls `/documents/status` every 3 seconds while anything is pending and reloads when a status changes.

---

## How a question gets answered

All of this lives in `app/rag.py`, called from `POST /api/chat` in `app/chat.py`.

1. **Check for documents.** If the user has no `ready` documents, the app says so and doesn't call the model.
2. **Load history.** The last `HISTORY_TURNS` question/answer pairs of the conversation are loaded. Failed turns (`is_error = 1`) are skipped.
3. **Retrieve.**
   - The question is embedded and searched in **that user's FAISS index only**, returning the top `TOP_K` chunks.
   - **Follow-up detection.** Questions like "which enzyme does it use?" don't mean much alone. So the app also searches with the previous question and the current question joined together. That combined search is used only if its best score is no more than `FOLLOWUP_MAX_DROP` below the previous question's own best score. A real follow-up barely changes the score (about 0.03), while an unrelated new question lowers it sharply (0.2 or more). Without this check, an unrelated question could borrow relevance from the previous topic.
   - Each chunk keeps its best score. Chunks scoring below `MIN_SCORE` (cosine similarity) are dropped, and at most `TOP_K` remain.
   - Every hit is looked up again in SQLite, filtered by `user_id` and by `status = 'ready'`. Even a damaged index can't return another user's text.
4. **Nothing relevant?** The app replies *"The uploaded documents do not provide enough information to answer this question."* without calling the model.
5. **Build the prompt.** A system prompt sets the rules: answer only from the retrieved context, use the conversation only to understand the question, reply with the exact "not enough information" sentence if the answer isn't there, never invent facts, and cite as `[Source N]`. The user message has three labelled sections:
   ```
   ### Retrieved context
   [Source 1: handbook.pdf, page 4]
   ...chunk text...

   ### Conversation so far
   User: ...
   Assistant: ...

   ### Current question
   ...
   ```
   Each history message is cut to 1,500 characters so the prompt fits small models' context windows.
6. **Call Ollama** (`llm.py`). A non-streaming `POST /api/chat` with `temperature = LLM_TEMPERATURE` and `num_ctx = LLM_NUM_CTX`, waiting up to `OLLAMA_TIMEOUT` seconds. Errors are turned into plain messages: Ollama not running, model not installed (with the `ollama pull` command), timeout, or an empty answer.
7. **Choose the sources to show.** If the model cited `[Source N]`, only those sources are shown. If it cited none, or only numbers that don't exist, all retrieved sources are shown. If it answered "not enough information", none are shown. Each source has its filename, page, score and a 240-character excerpt.
8. **Save.** The question and answer are stored in `messages`, with the sources as JSON. An answer is labelled with a model name only if a model was actually called. The first question becomes the conversation title (up to 60 characters).

---

## Project structure

```
rag-chatbot/
├── run.py                  Entry point: builds the app and starts Flask's threaded server
├── requirements.txt        Pinned Python dependencies
├── .env.example            Every setting with its default; copy to .env to override
├── .gitignore              Ignores .venv/, __pycache__/, .env and storage/
├── app/
│   ├── __init__.py         Application factory: config, secret key, DB init, CSRF,
│   │                       Flask-Login, blueprints, security headers, worker start
│   ├── config.py           Config class; reads every setting from the environment / .env
│   ├── db.py               SQLite schema, per-request connections, WAL mode
│   ├── auth.py             /register, /login, /logout; User model; safe redirects
│   ├── documents.py        /documents: upload, validation, delete, reprocess,
│   │                       rebuild index, status JSON
│   ├── processing.py       Background queue + worker: extract → chunk → embed → index
│   ├── extraction.py       PDF (PyMuPDF + Tesseract OCR fallback) and DOCX extraction
│   ├── chunking.py         Overlapping, boundary-aware chunker that never crosses pages
│   ├── embeddings.py       Lazily loaded, thread-safe Sentence Transformers model
│   ├── vectorstore.py      Per-user FAISS indexes: add, remove, search, self-repair
│   ├── rag.py              Retrieval, follow-up detection, prompt building, source selection
│   ├── llm.py              Ollama HTTP client: list installed models, chat, error mapping
│   ├── chat.py             Chat page, conversation history, POST /api/chat, GET /api/models
│   ├── static/
│   │   ├── style.css       All styling: design tokens, light/dark themes, responsive layout
│   │   └── chat.js         Chat page: send questions, render answers and citations
│   └── templates/
│       ├── base.html       Layout: top bar, navigation, flash messages, CSRF meta tag
│       ├── login.html      Login form
│       ├── register.html   Registration form
│       ├── documents.html  Upload form, document table, status polling
│       └── chat.html       Conversation sidebar, model picker, messages, composer
└── storage/                Created at runtime (git-ignored); see "Data storage"
```

---

## Installation (Windows)

### 1. Prerequisites

| Component | Why | Install |
|---|---|---|
| Python **3.12** | Runs the app. 3.12 has prebuilt wheels for faiss-cpu and torch. | https://www.python.org/downloads/ (the `py` launcher is used below) |
| Ollama | Runs the language models locally | https://ollama.com/download |
| Tesseract OCR | Only needed for **scanned** PDFs | UB-Mannheim build: https://github.com/UB-Mannheim/tesseract/wiki |

- A GPU is **not** required. Embeddings use a CPU build of PyTorch, and Ollama uses a GPU only if it finds a supported one.
- Text PDFs and DOCX files work without Tesseract. A scanned PDF uploaded without Tesseract fails with a message explaining how to install it.
- The default install path `C:\Program Files\Tesseract-OCR\tesseract.exe` is found automatically, as is `tesseract` on `PATH`. If it's somewhere else, set `TESSERACT_CMD` in `.env`. For other OCR languages, install their language data and set `OCR_LANG` (e.g. `eng+hin`).

### 2. Python environment

From the project folder, in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
# CPU-only PyTorch (avoids a ~2.5 GB CUDA download)
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

If PowerShell blocks `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call `.\.venv\Scripts\python.exe` directly.

On macOS or Linux, use `python3.12 -m venv .venv && source .venv/bin/activate`. The torch line is the same on Linux. On macOS, use a plain `pip install torch`.

### 3. Pull the models

Start Ollama (the desktop app runs it in the background, or run `ollama serve`), then:

```powershell
ollama pull gemma3:1b
ollama pull qwen2.5:1.5b
ollama pull smollm2:1.7b
ollama list
```

To use a different model, such as `gemma3:4b`, pull it and change `OLLAMA_MODELS` in `.env`. The app never switches to another model on its own. If the selected model isn't installed, the answer says so and shows the `ollama pull` command.

All three 1–2B models run on CPU with 8 GB+ RAM. An answer takes from a few seconds to about a minute, depending on your hardware.

### 4. Configure (optional)

```powershell
copy .env.example .env
```

Every setting has a default. See the [configuration reference](#configuration-reference) below.

### 5. Run

```powershell
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5000.

`run.py` starts Flask with `threaded=True`, so the UI stays responsive while a model is generating. The auto-reloader is off, so only one background worker runs.

**First run:** the embedding model (`sentence-transformers/all-MiniLM-L6-v2`, about 90 MB) is downloaded from Hugging Face the first time a document is processed. It is cached in `%USERPROFILE%\.cache\huggingface`, and after that everything works offline. Only the model is downloaded. Your documents are never sent anywhere.

---

## Configuration reference

All settings are environment variables, or lines in `.env` in the project root. Relative paths are resolved against the project folder. Defaults come from `app/config.py`.

### Flask and server

| Setting | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | generated | Signs session cookies. If unset, a random key is generated once and saved to `storage/secret_key`. |
| `HOST` | `127.0.0.1` | Address to listen on. Keep it on localhost (see [Limitations](#limitations)). |
| `PORT` | `5000` | Port to listen on. |

### Storage

| Setting | Default | Meaning |
|---|---|---|
| `STORAGE_DIR` | `storage` | Base folder for all runtime data. |
| `DATABASE_PATH` | `storage/app.db` | SQLite database file. |
| `UPLOAD_DIR` | `storage/uploads` | Uploaded files. |
| `INDEX_DIR` | `storage/indexes` | Per-user FAISS index files. |

### Uploads

| Setting | Default | Meaning |
|---|---|---|
| `MAX_UPLOAD_MB` | `50` | Maximum size of each file. |
| `MAX_FILES_PER_UPLOAD` | `10` | Maximum files in one upload. The whole request is capped at `MAX_UPLOAD_MB × MAX_FILES_PER_UPLOAD + 1` MB. |

### OCR

| Setting | Default | Meaning |
|---|---|---|
| `TESSERACT_CMD` | empty | Full path to `tesseract.exe`. Empty means search `PATH`, then the default Windows install folder. |
| `OCR_LANG` | `eng` | Tesseract language(s), e.g. `eng+hin`. |
| `OCR_DPI` | `200` | Resolution used to render a page before OCR. Higher is more accurate and slower. |
| `OCR_MIN_CHARS` | `20` | Pages with fewer embedded characters than this are OCR'd. |

### Chunking and retrieval

| Setting | Default | Meaning |
|---|---|---|
| `CHUNK_SIZE` | `1000` | Target chunk length in characters. |
| `CHUNK_OVERLAP` | `200` | Characters shared between neighbouring chunks (capped at half of `CHUNK_SIZE`). |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Any Sentence Transformers model. Changing it triggers an automatic index rebuild. |
| `TOP_K` | `5` | Maximum passages given to the model. |
| `MIN_SCORE` | `0.25` | Minimum cosine similarity (0–1) for a passage to count as relevant. |
| `HISTORY_TURNS` | `3` | Previous question/answer pairs sent to the model. |
| `FOLLOWUP_MAX_DROP` | `0.10` | How far the combined "previous + current question" search may score below the previous question alone and still count as a follow-up. |

### Ollama

| Setting | Default | Meaning |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Where Ollama is listening. |
| `OLLAMA_TIMEOUT` | `300` | Seconds to wait for an answer. |
| `OLLAMA_MODELS` | `Gemma 3=gemma3:1b,Qwen 2.5 1.5B=qwen2.5:1.5b,SmolLM2 1.7B=smollm2:1.7b` | Models offered in the dropdown, as comma-separated `Label=ollama-tag` pairs. |
| `LLM_TEMPERATURE` | `0.2` | Sampling temperature. Low values keep answers close to the text. |
| `LLM_NUM_CTX` | `4096` | Context window size, in tokens, requested from Ollama. |

---

## Using the app

1. **Register** at `/register`. Usernames are 3–40 characters (letters, digits, `.`, `_`, `-`), case-insensitive. Passwords need at least 8 characters.
2. **Documents page.** Upload one or more PDF/DOCX files. The table shows each file's status (`Pending` → `Processing` → `Ready` or `Failed`), pages, chunk count and upload time. Errors and warnings appear under the filename.
   - **Reprocess** extracts and indexes a document again, for example after installing Tesseract.
   - **Delete** removes the file, its chunks and its vectors.
   - **Rebuild my search index** re-embeds all your stored text into a fresh index.
3. **Chat page.**
   - Pick a model at the top. Models that aren't installed are marked, and a banner shows the `ollama pull` command. If Ollama isn't running, a red banner says so.
   - Type a question. **Enter** sends it and **Shift+Enter** adds a new line. The box grows as you type and stays editable while an answer is pending.
   - Each answer shows a **Sources** list: `[n]`, filename and a `p. N` tag. DOCX sources show `no page`. Click a source to see the excerpt. The model's tag is shown under the answer.
   - The left sidebar lists your conversations, newest first. **New conversation** starts a fresh one. Reopening a conversation restores its messages and model.

---

## Data storage and database schema

All paths can be configured. Defaults are relative to the project folder:

| Data | Location |
|---|---|
| SQLite database | `storage/app.db` |
| Uploaded files (renamed to random UUIDs) | `storage/uploads/<user_id>/<uuid>.pdf\|docx` |
| FAISS index, one per user | `storage/indexes/user_<user_id>.faiss` |
| Generated session key (if `SECRET_KEY` isn't set) | `storage/secret_key` |

### Tables (`app/db.py`)

| Table | Key columns | Notes |
|---|---|---|
| `users` | `id`, `username` (unique, case-insensitive), `password_hash`, `created_at` | Passwords stored as Werkzeug scrypt hashes. |
| `documents` | `id`, `user_id`, `original_name`, `stored_name`, `file_type`, `size_bytes`, `status`, `error`, `warning`, `page_count`, `chunk_count`, timestamps | `status` is `pending`, `processing`, `ready` or `failed`. |
| `chunks` | `id`, `user_id`, `document_id`, `page`, `chunk_index`, `text` | `page` is the 1-based PDF page, or `NULL` for DOCX. **`chunks.id` is also the vector ID in FAISS.** |
| `conversations` | `id`, `user_id`, `title`, `model`, timestamps | Remembers the last model used. |
| `messages` | `id`, `conversation_id`, `role`, `content`, `sources_json`, `model`, `is_error`, `created_at` | `role` is `user` or `assistant`. Error turns are kept for display but left out of future history. |

Foreign keys use `ON DELETE CASCADE`, so deleting a document removes its chunks. SQLite runs in WAL mode with a 30-second busy timeout.

Because each FAISS vector ID is a `chunks.id`, a search hit maps straight back to its user, document, page and text. SQLite is the source of truth, and an index can always be rebuilt from it.

---

## HTTP routes

| Method | Path | Login | Purpose |
|---|---|---|---|
| GET | `/` | – | Redirects to `/chat`. |
| GET, POST | `/register` | – | Create an account. |
| GET, POST | `/login` | – | Log in. Honours a safe, local `?next=` redirect. |
| POST | `/logout` | yes | Log out. |
| GET | `/chat` | yes | Chat page with a new, empty conversation. |
| GET | `/chat/<conversation_id>` | yes | Reopen one of your conversations (404 if it isn't yours). |
| POST | `/api/chat` | yes | JSON `{question, model, conversation_id?}` → `{conversation_id, title, messages}`. Needs the `X-CSRFToken` header. Questions are limited to 4,000 characters. |
| GET | `/api/models` | yes | Configured models, whether each is installed, and any Ollama error. |
| GET | `/documents/` | yes | Documents page. |
| GET | `/documents/status` | yes | JSON status of your documents (used for polling). |
| POST | `/documents/upload` | yes | Multipart upload, field name `files`. |
| POST | `/documents/<id>/delete` | yes | Delete a document, its chunks, its vectors and its file. |
| POST | `/documents/<id>/reprocess` | yes | Clear a document's chunks and queue it again. |
| POST | `/documents/rebuild-index` | yes | Rebuild your FAISS index from SQLite. |

---

## Security measures

This is a local, single-user-machine app, but it still follows sensible defaults:

- **Passwords** are hashed with Werkzeug's scrypt. Plain-text passwords are never stored.
- **CSRF protection** (Flask-WTF) on every form and on the JSON API. An expired token gives a friendly "session expired" message instead of an error page.
- **Session cookies** are `HttpOnly` and `SameSite=Lax`.
- **Per-user isolation everywhere.** Every query filters by `user_id`, each user has their own FAISS file, and search hits are checked again against SQLite.
- **Upload safety.** Extension allow-list, file-signature check, size limits, random UUID filenames on disk. The original filename is cleaned and used for display only, never as a path.
- **No open redirects.** `?next=` only accepts local paths.
- **No HTML injection in chat.** Jinja2 auto-escapes templates, and `chat.js` inserts all message text with `textContent`, never `innerHTML`.
- **Security headers** on every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- **No leaked server paths.** Detailed PDF/DOCX open errors are logged, and users see a general message.

---

## Frontend

- **No build step and no framework.** Templates are rendered by Flask, CSS and JS are served as static files.
- **Design.** A calm, document-focused look: graphite neutrals, one blue accent, a 4px spacing grid, a 56px top bar and a 768px chat column. The citation list under each answer is the main visual feature, with a monospace `p. N` page tag on every source.
- **Themes.** Light and dark palettes are defined as CSS custom properties and switch automatically with the operating system setting (`prefers-color-scheme`).
- **Responsive.** Below 760px the conversation sidebar collapses behind a toggle button.
- **Accessibility.** Visible focus rings, `aria-live` on the message list, labelled controls, and animations turned off under `prefers-reduced-motion`.
- **Chat behaviour** (`chat.js`). One question at a time. A temporary "Searching your documents and asking …" bubble appears while waiting. New conversations update the URL with `history.replaceState` and are added to the sidebar without a reload.

---

## Recovery and maintenance

- **Self-healing index.** When a user's index is loaded, it is checked against SQLite. If the file is missing, unreadable, built with a different embedding size, or its IDs don't match the user's chunk IDs (e.g. after a crash), it is **rebuilt automatically** from the stored chunk text.
- **Documents → Rebuild my search index** forces a rebuild.
- **Reprocess** extracts a single document again.
- **Changing `EMBEDDING_MODEL`** triggers an automatic rebuild on next use, because the vector size changes.
- **Interrupted processing** resumes on the next start: `pending` and `processing` documents are queued again.
- **Concurrency.** A per-user re-entrant lock serialises index changes, so deleting a document while it is being processed is handled safely.
- **Windows paths.** Index files are serialised in Python rather than with FAISS's own file I/O, which can fail on Windows paths containing non-ASCII characters.
- **Reset everything:** stop the app and delete the `storage/` folder.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Red banner "Cannot reach Ollama…" | Ollama isn't running. Start the desktop app or run `ollama serve`. Check `OLLAMA_URL`. |
| Banner "Not installed: `ollama pull …`" | Run the command shown, then reload the page. |
| Document `Failed`: "looks scanned and OCR is unavailable" | Install Tesseract (or set `TESSERACT_CMD`), then click **Reprocess**. |
| Document `Failed`: "Could not compute embeddings…" | The embedding model couldn't be downloaded on first run. Connect to the internet once and click **Reprocess**. |
| "The model … did not answer within 300 seconds" | Use a smaller model or raise `OLLAMA_TIMEOUT`. |
| "The uploaded documents do not provide enough information…" too often | Rephrase the question, or lower `MIN_SCORE` slightly (e.g. `0.2`). |
| Answers include unrelated passages | Raise `MIN_SCORE`, or start a new conversation when you change topic. |
| "Your session expired" | Reload the page. This happens if the secret key changed or the session cookie was cleared. |
| `Activate.ps1` is blocked | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or run `.\.venv\Scripts\python.exe` directly. |

---

## Limitations

- **DOCX files have no page numbers.** Word files don't store pagination, so DOCX sources show `no page` in the chat (and `page n/a` in the prompt).
- **Small models make mistakes.** 1–2B models sometimes ignore instructions, answer partly from general knowledge, or cite the wrong passage. Always check the cited sources. Answers are only as good as the retrieved passages.
  - In testing, SmolLM2 1.7B sometimes said "not enough information" even though the passage contained the answer. If that happens, try another model.
  - If irrelevant passages reach Qwen 2.5 1.5B, it may answer from its own knowledge. The `MIN_SCORE` gate and follow-up detection exist to stop that.
  - Follow-up detection is a heuristic. It reliably catches an unrelated question asked right after a self-contained one. After a chain of vague follow-ups ("which enzyme does it use?"), an unrelated question can still reach the model, and the model's grounding instructions are then the only safeguard. Start a new conversation when you change topic.
- **OCR quality** depends on scan quality and the installed Tesseract language data.
- **One document at a time.** Processing is sequential, and large scanned PDFs can take minutes.
- **Answers aren't streamed.** The full answer appears when the model finishes.
- **Not for network deployment.** This is a single-process app on Flask's built-in server, with no HTTPS and no rate limiting. Keep `HOST=127.0.0.1`.
- **Oversized uploads.** Files over `MAX_UPLOAD_MB` are rejected with a message. If a whole upload exceeds `MAX_UPLOAD_MB × MAX_FILES_PER_UPLOAD`, Flask stops reading the request, and the development server may reset the connection instead of showing the message.
