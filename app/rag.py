"""Retrieval-augmented answering: retrieve -> build prompt -> call the local model."""
import re

from . import llm, vectorstore

NOT_ENOUGH_INFO = "The uploaded documents do not provide enough information to answer this question."
NO_DOCUMENTS = (
    "You have no processed documents yet. Upload a PDF or DOCX on the Documents page "
    "and wait until its status is 'ready', then ask again."
)

SYSTEM_PROMPT = f"""You are a document question-answering assistant.

Rules:
1. Answer ONLY with information found in the "Retrieved context" section.
2. Use the "Conversation so far" section only to understand what the current question refers to. It is not a source of facts.
3. If the retrieved context does not contain the answer, reply exactly: "{NOT_ENOUGH_INFO}"
4. Never use outside knowledge. Never invent facts, numbers, names, definitions or quotations.
5. Cite the excerpts you used inline, like [Source 1] or [Source 2].
6. Be clear and concise."""

HISTORY_CHAR_LIMIT = 1500  # per message, keeps the prompt inside small models' context windows
SNIPPET_CHARS = 240


def _history(conn, conversation_id, turns):
    rows = conn.execute(
        """SELECT role, content FROM messages
           WHERE conversation_id = ? AND is_error = 0
           ORDER BY id DESC LIMIT ?""",
        (conversation_id, turns * 2),
    ).fetchall()
    return list(reversed(rows))


def _retrieve(cfg, conn, user_id, question, history):
    """Search with the question alone and, for follow-ups, with the previous
    question prepended (so "which enzyme does it use?" still finds the passage).

    The combined query is only trusted when it scores about as well as the
    previous question did on its own. A real follow-up barely changes the
    score; an unrelated new question drags it down sharply. Without this
    check, the previous topic would lift an unrelated question over MIN_SCORE
    and the model would get irrelevant context (and may answer from memory).
    Keeps each chunk's best score."""
    best = {}

    def collect(hits):
        for row, score in hits:
            if row["id"] not in best or score > best[row["id"]][1]:
                best[row["id"]] = (row, score)

    collect(vectorstore.search(cfg, conn, user_id, question, cfg["TOP_K"]))

    previous = [m["content"] for m in history if m["role"] == "user"]
    if previous:
        prev_hits = vectorstore.search(cfg, conn, user_id, previous[-1], 1)
        combined = vectorstore.search(cfg, conn, user_id, f"{previous[-1]}\n{question}", cfg["TOP_K"])
        if prev_hits and combined and combined[0][1] >= prev_hits[0][1] - cfg["FOLLOWUP_MAX_DROP"]:
            collect(combined)
    hits = sorted(best.values(), key=lambda h: h[1], reverse=True)
    return [h for h in hits if h[1] >= cfg["MIN_SCORE"]][: cfg["TOP_K"]]


def _page_label(page):
    return f"page {page}" if page else "page n/a"


def build_messages(question, hits, history):
    context = "\n\n".join(
        f"[Source {i}: {row['original_name']}, {_page_label(row['page'])}]\n{row['text']}"
        for i, (row, _score) in enumerate(hits, start=1)
    )
    if history:
        convo = "\n".join(
            f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content'][:HISTORY_CHAR_LIMIT]}"
            for m in history
        )
    else:
        convo = "(none)"
    user_prompt = (
        f"### Retrieved context\n{context}\n\n"
        f"### Conversation so far\n{convo}\n\n"
        f"### Current question\n{question}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]


def _sources(hits, answer):
    """Sources to display: the ones the model cited, or all retrieved if it cited none."""
    if NOT_ENOUGH_INFO.lower().rstrip(".") in answer.lower():
        return []
    cited = {int(n) for n in re.findall(r"\[Source\s*(\d+)", answer, flags=re.IGNORECASE)}
    chosen = [(i, h) for i, h in enumerate(hits, start=1) if not cited or i in cited]
    if not chosen:  # model cited numbers that don't exist
        chosen = list(enumerate(hits, start=1))
    out = []
    for i, (row, score) in chosen:
        text = " ".join(row["text"].split())
        out.append(
            {
                "n": i,
                "document_id": row["document_id"],
                "filename": row["original_name"],
                "page": row["page"],
                "score": round(score, 3),
                "snippet": text[:SNIPPET_CHARS] + ("…" if len(text) > SNIPPET_CHARS else ""),
            }
        )
    return out


def answer(cfg, conn, user_id, conversation_id, question, model):
    """Return {"content", "sources", "is_error", "model_used"}. Raises llm.LLMError for model failures.

    model_used is False when the reply was produced without calling the model."""
    ready = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE user_id = ? AND status = 'ready'", (user_id,)
    ).fetchone()[0]
    if not ready:
        return {"content": NO_DOCUMENTS, "sources": [], "is_error": False, "model_used": False}

    history = _history(conn, conversation_id, cfg["HISTORY_TURNS"])
    hits = _retrieve(cfg, conn, user_id, question, history)
    if not hits:
        return {"content": NOT_ENOUGH_INFO, "sources": [], "is_error": False, "model_used": False}

    reply = llm.chat(cfg, model, build_messages(question, hits, history))
    return {"content": reply, "sources": _sources(hits, reply), "is_error": False, "model_used": True}
