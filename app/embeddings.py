"""Sentence Transformers embedding model (loaded lazily, shared by all threads)."""
import threading

import numpy as np

_model = None
_model_name = None
_lock = threading.Lock()


def get_model(name):
    global _model, _model_name
    with _lock:
        if _model is None or _model_name != name:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(name)
            _model_name = name
        return _model


def dimension(name):
    model = get_model(name)
    getter = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    return getter()


def embed(texts, name, batch_size=32):
    """Return float32 L2-normalised embeddings, shape (len(texts), dim)."""
    model = get_model(name)
    vectors = model.encode(
        list(texts),
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return np.ascontiguousarray(vectors, dtype="float32")
