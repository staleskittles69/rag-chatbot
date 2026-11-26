"""Chat page, conversation history and the question-answer endpoint."""
import json

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from . import llm, rag
from .db import get_db

bp = Blueprint("chat", __name__)

MAX_QUESTION_CHARS = 4000


def _owned_conversation(conversation_id):
    conv = get_db().execute(
        "SELECT * FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, current_user.id)
    ).fetchone()
    if conv is None:
        abort(404)
    return conv


def _message_dict(row):
    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "sources": json.loads(row["sources_json"]) if row["sources_json"] else [],
        "model": row["model"],
        "is_error": bool(row["is_error"]),
    }


@bp.route("/")
def home():
    return redirect(url_for("chat.index"))


@bp.route("/chat")
@bp.route("/chat/<int:conversation_id>")
@login_required
def index(conversation_id=None):
    db = get_db()
    conversation, messages = None, []
    if conversation_id is not None:
        conversation = _owned_conversation(conversation_id)
        messages = [
            _message_dict(r)
            for r in db.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
            )
        ]
    conversations = db.execute(
        "SELECT id, title, updated_at FROM conversations WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
        (current_user.id,),
    ).fetchall()
    ready_docs = db.execute(
        "SELECT COUNT(*) FROM documents WHERE user_id = ? AND status = 'ready'", (current_user.id,)
    ).fetchone()[0]
    models, ollama_error = llm.model_status(current_app.config)
    selected = conversation["model"] if conversation and conversation["model"] else None
    if selected not in {m["tag"] for m in models}:
        selected = next((m["tag"] for m in models if m["installed"]), models[0]["tag"])
    return render_template(
        "chat.html",
        conversation=conversation,
        messages=messages,
        conversations=conversations,
        models=models,
        selected_model=selected,
        ollama_error=ollama_error,
        ready_docs=ready_docs,
    )


@bp.route("/api/models")
@login_required
def models():
    models, error = llm.model_status(current_app.config)
    return jsonify(models=models, error=error)


@bp.route("/api/chat", methods=["POST"])
@login_required
def ask():
    cfg = current_app.config
    data = request.get_json(silent=True) or {}
    question = str(data.get("question", "")).strip()
    model = str(data.get("model", "")).strip()
    conversation_id = data.get("conversation_id")

    if not question:
        return jsonify(error="Please enter a question."), 400
    if len(question) > MAX_QUESTION_CHARS:
        return jsonify(error=f"Questions are limited to {MAX_QUESTION_CHARS} characters."), 400
    if model not in {tag for _label, tag in cfg["OLLAMA_MODELS"]}:
        return jsonify(error="Unknown model. Choose one of the listed models."), 400

    db = get_db()
    if conversation_id is not None:
        try:
            conversation_id = int(conversation_id)
        except (TypeError, ValueError):
            abort(400)
        _owned_conversation(conversation_id)  # 404 if not this user's
    else:
        title = question if len(question) <= 60 else question[:57] + "…"
        cur = db.execute(
            "INSERT INTO conversations (user_id, title, model) VALUES (?, ?, ?)",
            (current_user.id, title, model),
        )
        db.commit()
        conversation_id = cur.lastrowid

    try:
        result = rag.answer(cfg, db, current_user.id, conversation_id, question, model)
    except llm.LLMError as exc:
        result = {"content": str(exc), "sources": [], "is_error": True}
    except Exception as exc:  # noqa: BLE001 - keep the app alive and tell the user
        current_app.logger.exception("Answering failed")
        result = {"content": f"Something went wrong while answering: {exc}", "sources": [], "is_error": True}

    flag = 1 if result["is_error"] else 0  # failed turns are excluded from future history
    user_cur = db.execute(
        "INSERT INTO messages (conversation_id, role, content, model, is_error) VALUES (?, 'user', ?, ?, ?)",
        (conversation_id, question, model, flag),
    )
    bot_cur = db.execute(
        """INSERT INTO messages (conversation_id, role, content, sources_json, model, is_error)
           VALUES (?, 'assistant', ?, ?, ?, ?)""",
        # Only label the reply with a model if that model was actually asked.
        (conversation_id, result["content"], json.dumps(result["sources"]),
         model if result.get("model_used", True) else None, flag),
    )
    db.execute(
        "UPDATE conversations SET model = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
        (model, conversation_id, current_user.id),
    )
    db.commit()

    rows = db.execute(
        "SELECT * FROM messages WHERE id IN (?, ?) ORDER BY id", (user_cur.lastrowid, bot_cur.lastrowid)
    ).fetchall()
    conv = _owned_conversation(conversation_id)
    return jsonify(
        conversation_id=conversation_id,
        title=conv["title"],
        messages=[_message_dict(r) for r in rows],
    )
