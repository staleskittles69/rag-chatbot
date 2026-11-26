"""Per-user FAISS indexes.

Layout: one file per user, `<INDEX_DIR>/user_<id>.faiss`, holding an
IndexIDMap2(IndexFlatIP). The vector id is the `chunks.id` row id, so every
search hit maps straight back to (user, document, page, text) in SQLite.

The SQLite `chunks` table is the source of truth. When an index file is
missing, unreadable, built with a different embedding size, or its ids do not
match the user's chunk ids, it is rebuilt from the stored chunk text.
"""
import logging
import os
import threading
from pathlib import Path

import faiss
import numpy as np

from . import embeddings

log = logging.getLogger(__name__)

_locks = {}
_locks_guard = threading.Lock()


def user_lock(user_id):
    with _locks_guard:
        return _locks.setdefault(int(user_id), threading.RLock())


def index_path(cfg, user_id):
    return Path(cfg["INDEX_DIR"]) / f"user_{int(user_id)}.faiss"


def _new_index(dim):
    return faiss.IndexIDMap2(faiss.IndexFlatIP(dim))


def _save(index, path):
    """Atomic write via a temp file. Serialising in Python avoids FAISS's own
    file I/O, which can fail on Windows paths with non-ASCII characters."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = faiss.serialize_index(index)
    tmp = path.with_suffix(".faiss.tmp")
    with open(tmp, "wb") as fh:
        fh.write(data.tobytes())
    os.replace(tmp, path)


def _read(path):
    with open(path, "rb") as fh:
        data = np.frombuffer(fh.read(), dtype="uint8")
    return faiss.deserialize_index(data)


def _index_ids(index):
    return set(faiss.vector_to_array(index.id_map).tolist()) if index.ntotal else set()


def rebuild(cfg, conn, user_id):
    """Re-embed every stored chunk of this user and write a fresh index."""
    name = cfg["EMBEDDING_MODEL"]
    with user_lock(user_id):
        rows = conn.execute(
            "SELECT id, text FROM chunks WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()
        index = _new_index(embeddings.dimension(name))
        batch = 256
        for start in range(0, len(rows), batch):
            part = rows[start : start + batch]
            vectors = embeddings.embed([r["text"] for r in part], name)
            index.add_with_ids(vectors, np.array([r["id"] for r in part], dtype="int64"))
        _save(index, index_path(cfg, user_id))
        log.info("Rebuilt FAISS index for user %s with %d vectors", user_id, index.ntotal)
        return index


def load(cfg, conn, user_id):
    """Load the user's index, rebuilding it if it is missing or out of sync."""
    path = index_path(cfg, user_id)
    with user_lock(user_id):
        db_ids = {
            r["id"] for r in conn.execute("SELECT id FROM chunks WHERE user_id = ?", (user_id,))
        }
        reason = None
        index = None
        if not path.exists():
            reason = "missing"
        else:
            try:
                index = _read(path)
            except Exception as exc:  # noqa: BLE001
                reason = f"unreadable ({exc})"
            else:
                if index.d != embeddings.dimension(cfg["EMBEDDING_MODEL"]):
                    reason = "embedding dimension changed"
                elif _index_ids(index) != db_ids:
                    reason = "out of sync with database"
        if reason is None:
            return index
        if not db_ids and reason == "missing":
            return None  # user simply has no indexed chunks yet
        log.warning("FAISS index for user %s is %s; rebuilding", user_id, reason)
        return rebuild(cfg, conn, user_id)


def add_document_chunks(cfg, conn, user_id, document_id, chunks, vectors):
    """Insert chunk rows and their vectors together.

    chunks: [(page, chunk_index, text)]; vectors: array aligned with chunks.
    The caller commits `conn` after this returns; if anything fails the caller
    rolls back, and the next `load` repairs the index from the database.
    """
    with user_lock(user_id):
        index = load(cfg, conn, user_id) or _new_index(vectors.shape[1])
        ids = []
        for page, chunk_index, text in chunks:
            cur = conn.execute(
                "INSERT INTO chunks (user_id, document_id, page, chunk_index, text) VALUES (?, ?, ?, ?, ?)",
                (user_id, document_id, page, chunk_index, text),
            )
            ids.append(cur.lastrowid)
        index.add_with_ids(vectors, np.array(ids, dtype="int64"))
        _save(index, index_path(cfg, user_id))


def remove_document_chunks(cfg, conn, user_id, document_id):
    """Delete a document's chunk rows and their vectors. Caller commits."""
    with user_lock(user_id):
        ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM chunks WHERE user_id = ? AND document_id = ?", (user_id, document_id)
            )
        ]
        if not ids:
            return 0
        index = load(cfg, conn, user_id)
        conn.execute("DELETE FROM chunks WHERE user_id = ? AND document_id = ?", (user_id, document_id))
        if index is not None:
            index.remove_ids(np.array(ids, dtype="int64"))
            _save(index, index_path(cfg, user_id))
        return len(ids)


def search(cfg, conn, user_id, query, top_k):
    """Return [(chunk_row, score)] for this user's chunks, best first."""
    index = load(cfg, conn, user_id)
    if index is None or index.ntotal == 0:
        return []
    vector = embeddings.embed([query], cfg["EMBEDDING_MODEL"])
    with user_lock(user_id):
        scores, ids = index.search(vector, min(top_k, index.ntotal))
    hits = [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i != -1]
    if not hits:
        return []
    placeholders = ",".join("?" * len(hits))
    # The user_id filter is a second guard: even a wrong index could not leak another user's text.
    rows = conn.execute(
        f"""SELECT c.id, c.document_id, c.page, c.text, d.original_name
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE c.user_id = ? AND d.user_id = ? AND d.status = 'ready'
              AND c.id IN ({placeholders})""",
        (user_id, user_id, *[h[0] for h in hits]),
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    return [(by_id[i], s) for i, s in hits if i in by_id]
