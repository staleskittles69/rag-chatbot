"""Application configuration.

Every setting can be overridden with an environment variable (or a line in
`.env` at the project root). See `.env.example` for the full list.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _int(name, default):
    return int(os.environ.get(name, default))


def _float(name, default):
    return float(os.environ.get(name, default))


def _path(name, default):
    value = Path(os.environ.get(name, default))
    return value if value.is_absolute() else (PROJECT_ROOT / value)


def _parse_models(raw):
    """Parse 'Label=tag,Label=tag' into an ordered list of (label, tag)."""
    models = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        label, sep, tag = item.partition("=")
        if not sep or not label.strip() or not tag.strip():
            raise ValueError(f"Invalid OLLAMA_MODELS entry: {item!r} (expected Label=tag)")
        models.append((label.strip(), tag.strip()))
    if not models:
        raise ValueError("OLLAMA_MODELS must list at least one model")
    return models


class Config:
    # --- Flask / security -------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY")  # generated and persisted if unset
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    WTF_CSRF_TIME_LIMIT = None  # token valid for the whole session

    # --- Storage -------------------------------------------------------------
    STORAGE_DIR = _path("STORAGE_DIR", "storage")
    DATABASE_PATH = _path("DATABASE_PATH", str(STORAGE_DIR / "app.db"))
    UPLOAD_DIR = _path("UPLOAD_DIR", str(STORAGE_DIR / "uploads"))
    INDEX_DIR = _path("INDEX_DIR", str(STORAGE_DIR / "indexes"))

    # --- Uploads -------------------------------------------------------------
    MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 50)  # per file
    MAX_FILES_PER_UPLOAD = _int("MAX_FILES_PER_UPLOAD", 10)
    # Request-level cap (all files in one upload + form overhead); per-file size is checked in documents.py.
    MAX_CONTENT_LENGTH = (MAX_UPLOAD_MB * MAX_FILES_PER_UPLOAD + 1) * 1024 * 1024

    # --- Extraction / OCR ------------------------------------------------------
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")  # empty = find on PATH / default install dir
    OCR_LANG = os.environ.get("OCR_LANG", "eng")
    OCR_DPI = _int("OCR_DPI", 200)
    OCR_MIN_CHARS = _int("OCR_MIN_CHARS", 20)  # pages with less embedded text than this get OCR'd

    # --- Chunking / retrieval -------------------------------------------------
    CHUNK_SIZE = _int("CHUNK_SIZE", 1000)
    CHUNK_OVERLAP = _int("CHUNK_OVERLAP", 200)
    EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    TOP_K = _int("TOP_K", 5)
    MIN_SCORE = _float("MIN_SCORE", 0.25)  # cosine similarity threshold
    HISTORY_TURNS = _int("HISTORY_TURNS", 3)  # previous question/answer pairs given to the model
    # A question is treated as a follow-up (searched together with the previous question) only if
    # that combined search scores no more than this much below the previous question on its own.
    FOLLOWUP_MAX_DROP = _float("FOLLOWUP_MAX_DROP", 0.10)

    # --- Ollama ------------------------------------------------------------------
    OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    OLLAMA_TIMEOUT = _int("OLLAMA_TIMEOUT", 300)
    OLLAMA_MODELS = _parse_models(
        os.environ.get(
            "OLLAMA_MODELS",
            "Gemma 3=gemma3:1b,Qwen 2.5 1.5B=qwen2.5:1.5b,SmolLM2 1.7B=smollm2:1.7b",
        )
    )
    LLM_TEMPERATURE = _float("LLM_TEMPERATURE", 0.2)
    LLM_NUM_CTX = _int("LLM_NUM_CTX", 4096)
