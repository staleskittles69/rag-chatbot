"""Background document processing: extract -> chunk -> embed -> index.

A single worker thread processes uploads one at a time so large OCR jobs do
not block web requests and do not compete for CPU with each other.
"""
import logging
import queue
import threading
from pathlib import Path

from . import embeddings, vectorstore
from .chunking import chunk_segments
from .db import connect
from .extraction import ExtractionError, extract

log = logging.getLogger(__name__)

_queue = queue.Queue()
_started = False
_start_lock = threading.Lock()


def stored_file_path(cfg, user_id, stored_name):
    return Path(cfg["UPLOAD_DIR"]) / str(int(user_id)) / stored_name


def _set_status(conn, doc_id, status, error=None, warning=None):
    conn.execute(
        "UPDATE documents SET status = ?, error = ?, warning = ?, updated_at = datetime('now') WHERE id = ?",
        (status, error, warning, doc_id),
    )
    conn.commit()


def process_document(cfg, doc_id):
    conn = connect(cfg["DATABASE_PATH"])
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if doc is None:
            return  # deleted while queued
        user_id = doc["user_id"]
        _set_status(conn, doc_id, "processing")

        try:
            path = stored_file_path(cfg, user_id, doc["stored_name"])
            if not path.is_file():
                raise ExtractionError("The uploaded file is missing from storage.")
            result = extract(str(path), doc["file_type"], cfg)
            chunks = chunk_segments(result.segments, cfg["CHUNK_SIZE"], cfg["CHUNK_OVERLAP"])
            if not chunks:
                raise ExtractionError("No text chunks could be produced from this document.")
        except ExtractionError as exc:
            _set_status(conn, doc_id, "failed", error=str(exc))
            return

        try:
            vectors = embeddings.embed([c[2] for c in chunks], cfg["EMBEDDING_MODEL"])
        except Exception as exc:  # noqa: BLE001
            log.exception("Embedding failed for document %s", doc_id)
            _set_status(
                conn,
                doc_id,
                "failed",
                error=(
                    f"Could not compute embeddings with '{cfg['EMBEDDING_MODEL']}': {exc}. "
                    "The first run must download this model from Hugging Face."
                ),
            )
            return

        warning = " ".join(result.warnings) or None
        with vectorstore.user_lock(user_id):
            # Stop if the document was deleted while we were working.
            if conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone() is None:
                return
            try:
                vectorstore.remove_document_chunks(cfg, conn, user_id, doc_id)  # reprocessing
                vectorstore.add_document_chunks(cfg, conn, user_id, doc_id, chunks, vectors)
                conn.execute(
                    """UPDATE documents SET status = 'ready', error = NULL, warning = ?,
                       page_count = ?, chunk_count = ?, updated_at = datetime('now') WHERE id = ?""",
                    (warning, result.page_count, len(chunks), doc_id),
                )
                conn.commit()
            except Exception as exc:  # noqa: BLE001
                conn.rollback()
                log.exception("Indexing failed for document %s", doc_id)
                _set_status(conn, doc_id, "failed", error=f"Indexing failed: {exc}")
    except Exception as exc:  # noqa: BLE001 - never let the worker die
        log.exception("Unexpected error processing document %s", doc_id)
        try:
            _set_status(conn, doc_id, "failed", error=f"Unexpected error: {exc}")
        except Exception:  # noqa: BLE001
            pass
    finally:
        conn.close()


def _worker(cfg):
    while True:
        doc_id = _queue.get()
        try:
            process_document(cfg, doc_id)
        finally:
            _queue.task_done()


def enqueue(doc_id):
    _queue.put(int(doc_id))


def start_worker(cfg):
    """Start the worker thread once and re-queue documents left unfinished by a previous run."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    conn = connect(cfg["DATABASE_PATH"])
    try:
        rows = conn.execute(
            "SELECT id FROM documents WHERE status IN ('pending', 'processing') ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    threading.Thread(target=_worker, args=(cfg,), name="doc-processor", daemon=True).start()
    for row in rows:
        enqueue(row["id"])
