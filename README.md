# DocChat — Local RAG Chatbot

A locally run Flask web app. You upload PDF and DOCX files, ask questions about them, and get answers from a small local language model running in [Ollama](https://ollama.com). Each answer cites the source file and page.

Everything stays on your machine. Documents, embeddings, the vector index and model inference are all local. No hosted AI API is used.

## Features

- Accounts: register, log in and log out. Passwords are stored as salted hashes (Werkzeug scrypt).
- Upload PDF and DOCX files. Type, content and size are validated, and files are stored under random names.
- PDF text extraction per page. Scanned pages fall back to **Tesseract OCR**.
- DOCX extraction, including tables.
- Overlapping text chunks, **Sentence Transformers** embeddings and a **FAISS** (CPU) index per user.
- Model selector with **Gemma 3**, **Qwen 2.5 1.5B** and **SmolLM2 1.7B**. Each option shows whether it is installed.
- Answers grounded in the retrieved passages. If the documents don't support an answer, the model is told to say so.
- Sources shown under every answer as `📄 file · page N`. Expand a source to see the matching excerpt.
- Saved conversations. You can start a new one or reopen an old one, and follow-up questions use recent history.
- Each user sees and searches only their own documents and conversations.

## 1. Prerequisites (Windows)

| Component | Why | Install |
|---|---|---|
| Python **3.12** | Runs the app. 3.12 has prebuilt wheels for faiss-cpu and torch. | https://www.python.org/downloads/ (the `py` launcher is used below) |
| Ollama | Local model inference | https://ollama.com/download |
| Tesseract OCR | Only needed for **scanned** PDFs | UB-Mannheim build: https://github.com/UB-Mannheim/tesseract/wiki |

Notes:
- A GPU is **not** required. Embeddings use a CPU build of PyTorch, and Ollama uses a GPU only if it finds a supported one.
- Text PDFs and DOCX files work without Tesseract. A scanned PDF uploaded without Tesseract fails with an error explaining how to install it.
- The default Tesseract installer path, `C:\Program Files\Tesseract-OCR\tesseract.exe`, is detected automatically. If you installed it somewhere else, set `TESSERACT_CMD` in `.env`. For other OCR languages, install their language data and set `OCR_LANG` (e.g. `eng+hin`).

## 2. Set up the Python environment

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

On macOS or Linux, use `python3.12 -m venv .venv && source .venv/bin/activate`. The torch line is the same on Linux. On macOS use a plain `pip install torch`.

## 3. Pull the models

Start Ollama (the desktop app runs it in the background, or run `ollama serve`), then:

```powershell
ollama pull gemma3:1b
ollama pull qwen2.5:1.5b
ollama pull smollm2:1.7b
ollama list
```

These three tags are the defaults. To use a different size, such as `gemma3:4b`, pull it and change `OLLAMA_MODELS` in `.env`. The app never switches to a different model on its own. If the selected model isn't installed, the answer says so and shows the `ollama pull` command.

Rough guide: all three 1–2B models run on CPU with 8 GB+ RAM. Speed depends on your hardware, and answers can take from a few seconds to a minute.

## 4. Configure (optional)

```powershell
copy .env.example .env
```

Every setting has a default. See `.env.example` for the full list: storage paths, per-file upload size and files per upload, chunk size and overlap, `TOP_K`, `MIN_SCORE`, history length, embedding model, Ollama URL and model tags, and Tesseract path.

## 5. Run

```powershell
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5000, register an account, upload documents on **Documents**, wait until each shows **ready**, then ask questions on **Chat**.

**First run:** the embedding model (`sentence-transformers/all-MiniLM-L6-v2`, about 90 MB) is downloaded from Hugging Face the first time a document is processed. It is cached in `%USERPROFILE%\.cache\huggingface` and after that works offline. Only the model is downloaded; your documents are never sent anywhere.

## Where data is stored

All paths can be configured. Defaults are relative to the project folder:

| Data | Location |
|---|---|
| SQLite database (users, documents, chunks with text and page, conversations, messages) | `storage/app.db` |
| Uploaded files (renamed to random UUIDs) | `storage/uploads/<user_id>/<uuid>.pdf\|docx` |
| FAISS index, one per user | `storage/indexes/user_<user_id>.faiss` |
| Auto-generated session key (if `SECRET_KEY` isn't set) | `storage/secret_key` |

Vector IDs in each FAISS index are the `chunks.id` rows in SQLite. That is how a search hit maps back to its user, document, page and text.

## How it works: upload to answer

1. **Upload.** The extension and file signature are checked (`%PDF-`, or a ZIP containing `word/document.xml`) and the size limit is enforced. The file is saved as `uploads/<user>/<uuid>.<ext>` and a `documents` row is created with status `pending`.
2. **Process.** A background worker extracts the text.
   - PDF: text is extracted per page with PyMuPDF. Pages with almost no text are rendered to images and OCR'd with Tesseract.
   - DOCX: paragraphs and tables are read in document order.
3. **Chunk.** Each page is split into overlapping chunks of about 1000 characters. Chunks never span pages, so page citations are exact.
4. **Embed and index.** Chunks are embedded with Sentence Transformers and normalized. They are stored in SQLite and added to the user's FAISS `IndexIDMap2(IndexFlatIP)`, which uses cosine similarity. The status becomes `ready`, or `failed` with a reason.
5. **Ask.** The question is embedded and searched in **that user's index only**. To support follow-ups, the question is also searched together with the previous question. That combined search only counts if it scores about as well as the previous question on its own (`FOLLOWUP_MAX_DROP`). Otherwise the question is treated as a new topic, so an unrelated question can't borrow relevance from the last one. Hits are re-checked against the user's own rows in SQLite. The app keeps the top-K hits with a similarity of at least `MIN_SCORE`.
6. **Prompt.** The selected Ollama model gets grounding rules, then three clearly separated sections: *Retrieved context* (each passage tagged with its file and page), *Conversation so far*, and *Current question*.
7. **Answer.** The reply and its sources are saved to the conversation and shown with `file · page`.

If nothing relevant is retrieved, the app replies "The uploaded documents do not provide enough information…" without calling the model.

## Recovery

- If an index file is missing, corrupt, or out of sync with the database (e.g. after a crash), it is **rebuilt automatically** from the chunk text stored in SQLite the next time it is used.
- **Documents → Rebuild my search index** forces a rebuild.
- **Reprocess** re-extracts a document, for example after installing Tesseract for a scanned PDF that failed.
- Changing `EMBEDDING_MODEL` triggers an automatic rebuild, because the vector size changes.

## Limitations

- **DOCX page numbers aren't available.** Word files don't store pagination, so DOCX sources show `page n/a`.
- Small 1–2B models sometimes ignore instructions. They can answer partly from general knowledge or cite the wrong passage. Always check the cited sources. Answers are only as good as the retrieved passages.
  - In testing, SmolLM2 1.7B sometimes said "not enough information" even though the passage contained the answer. If that happens, try another model.
  - If irrelevant passages reach Qwen 2.5 1.5B, it may answer from its own knowledge. The `MIN_SCORE` gate and follow-up detection exist to stop irrelevant passages from reaching the model.
  - Follow-up detection is a heuristic. It reliably catches an unrelated question asked right after a self-contained one. After a chain of vague follow-ups ("which enzyme does it use?"), an unrelated question can still reach the model. When that happens, the model's grounding instructions are the only safeguard. Start a new conversation when you change topic.
- OCR quality depends on scan quality and Tesseract language data.
- Processing runs one document at a time. Large scanned PDFs can take minutes.
- This is a single-process local app run on Flask's built-in server. It isn't hardened for deployment on a network, and there is no HTTPS and no rate limiting.
- Files over `MAX_UPLOAD_MB` are rejected with a message. If one upload is larger than `MAX_UPLOAD_MB × MAX_FILES_PER_UPLOAD` in total, Flask stops reading the request. Flask's development server may then reset the connection instead of showing the message.
