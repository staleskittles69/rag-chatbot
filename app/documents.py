"""Document upload and management routes."""
import re
import uuid
import zipfile
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from . import processing, vectorstore
from .db import get_db

bp = Blueprint("documents", __name__, url_prefix="/documents")

ALLOWED = {"pdf", "docx"}


def _display_name(filename):
    """Original filename, for display only (never used as a filesystem path)."""
    name = re.split(r"[\\/]", filename or "")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:200] or "untitled"


def _looks_valid(path, file_type):
    try:
        if file_type == "pdf":
            with open(path, "rb") as fh:
                return b"%PDF-" in fh.read(1024)
        if file_type == "docx":
            if not zipfile.is_zipfile(path):
                return False
            with zipfile.ZipFile(path) as zf:
                return "word/document.xml" in zf.namelist()
    except OSError:
        return False
    return False


def get_owned_document(doc_id):
    doc = get_db().execute(
        "SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, current_user.id)
    ).fetchone()
    if doc is None:
        abort(404)
    return doc


@bp.app_errorhandler(413)
def too_large(_err):
    cfg = current_app.config
    msg = (
        f"Upload is too large. Each file may be up to {cfg['MAX_UPLOAD_MB']} MB, "
        f"with at most {cfg['MAX_FILES_PER_UPLOAD']} files per upload."
    )
    if request.path.startswith("/documents"):
        flash(msg, "error")
        return redirect(url_for("documents.index"))
    return jsonify(error=msg), 413


@bp.route("/")
@login_required
def index():
    docs = get_db().execute(
        "SELECT * FROM documents WHERE user_id = ? ORDER BY created_at DESC, id DESC", (current_user.id,)
    ).fetchall()
    return render_template(
        "documents.html",
        documents=docs,
        max_mb=current_app.config["MAX_UPLOAD_MB"],
        max_files=current_app.config["MAX_FILES_PER_UPLOAD"],
    )


@bp.route("/status")
@login_required
def status():
    rows = get_db().execute(
        """SELECT id, status, error, warning, page_count, chunk_count
           FROM documents WHERE user_id = ? ORDER BY id""",
        (current_user.id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@bp.route("/upload", methods=["POST"])
@login_required
def upload():
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        flash("Choose at least one PDF or DOCX file.", "error")
        return redirect(url_for("documents.index"))

    cfg = current_app.config
    if len(files) > cfg["MAX_FILES_PER_UPLOAD"]:
        flash(f"Upload at most {cfg['MAX_FILES_PER_UPLOAD']} files at a time.", "error")
        return redirect(url_for("documents.index"))
    max_bytes = cfg["MAX_UPLOAD_MB"] * 1024 * 1024
    user_dir = Path(cfg["UPLOAD_DIR"]) / str(int(current_user.id))
    user_dir.mkdir(parents=True, exist_ok=True)
    db = get_db()
    accepted = 0
    for f in files:
        name = _display_name(f.filename)
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED:
            flash(f"'{name}' was rejected: only PDF and DOCX files are supported.", "error")
            continue
        stored_name = f"{uuid.uuid4().hex}.{ext}"
        path = user_dir / stored_name
        f.save(path)
        size = path.stat().st_size
        if size == 0:
            path.unlink(missing_ok=True)
            flash(f"'{name}' was rejected: the file is empty.", "error")
            continue
        if size > max_bytes:
            path.unlink(missing_ok=True)
            flash(f"'{name}' was rejected: it is larger than {cfg['MAX_UPLOAD_MB']} MB.", "error")
            continue
        if not _looks_valid(path, ext):
            path.unlink(missing_ok=True)
            flash(f"'{name}' was rejected: it is not a valid {ext.upper()} file.", "error")
            continue
        cur = db.execute(
            """INSERT INTO documents (user_id, original_name, stored_name, file_type, size_bytes)
               VALUES (?, ?, ?, ?, ?)""",
            (current_user.id, name, stored_name, ext, size),
        )
        db.commit()
        processing.enqueue(cur.lastrowid)
        accepted += 1
    if accepted:
        flash(f"{accepted} file(s) uploaded. Processing has started.", "success")
    return redirect(url_for("documents.index"))


@bp.route("/<int:doc_id>/delete", methods=["POST"])
@login_required
def delete(doc_id):
    doc = get_owned_document(doc_id)
    cfg = current_app.config
    db = get_db()
    with vectorstore.user_lock(current_user.id):
        vectorstore.remove_document_chunks(cfg, db, current_user.id, doc_id)
        db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (doc_id, current_user.id))
        db.commit()
    processing.stored_file_path(cfg, current_user.id, doc["stored_name"]).unlink(missing_ok=True)
    flash(f"Deleted '{doc['original_name']}'.", "success")
    return redirect(url_for("documents.index"))


@bp.route("/<int:doc_id>/reprocess", methods=["POST"])
@login_required
def reprocess(doc_id):
    doc = get_owned_document(doc_id)
    db = get_db()
    with vectorstore.user_lock(current_user.id):
        vectorstore.remove_document_chunks(current_app.config, db, current_user.id, doc_id)
        db.execute(
            """UPDATE documents SET status = 'pending', error = NULL, warning = NULL, chunk_count = 0,
               updated_at = datetime('now') WHERE id = ? AND user_id = ?""",
            (doc_id, current_user.id),
        )
        db.commit()
    processing.enqueue(doc_id)
    flash(f"Reprocessing '{doc['original_name']}'.", "success")
    return redirect(url_for("documents.index"))


@bp.route("/rebuild-index", methods=["POST"])
@login_required
def rebuild_index():
    try:
        index = vectorstore.rebuild(current_app.config, get_db(), current_user.id)
        flash(f"Search index rebuilt ({index.ntotal} chunks).", "success")
    except Exception as exc:  # noqa: BLE001
        current_app.logger.exception("Index rebuild failed")
        flash(f"Index rebuild failed: {exc}", "error")
    return redirect(url_for("documents.index"))
