"""Minimal client for the local Ollama HTTP API."""
import requests


class LLMError(Exception):
    """User-facing error from the model layer."""


class OllamaUnavailable(LLMError):
    pass


class ModelNotInstalled(LLMError):
    pass


def _normalise(tag):
    return tag if ":" in tag else f"{tag}:latest"


def _unavailable(cfg):
    return OllamaUnavailable(
        f"Cannot reach Ollama at {cfg['OLLAMA_URL']}. Start the Ollama app (or run `ollama serve`) and try again."
    )


def installed_models(cfg):
    """Return the set of model tags installed in Ollama. Raises OllamaUnavailable."""
    try:
        resp = requests.get(f"{cfg['OLLAMA_URL']}/api/tags", timeout=5)
        resp.raise_for_status()
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise _unavailable(cfg) from exc
    except requests.RequestException as exc:
        raise OllamaUnavailable(f"Ollama returned an error when listing models: {exc}") from exc
    return {_normalise(m.get("name") or m.get("model", "")) for m in resp.json().get("models", [])}


def model_status(cfg):
    """[{label, tag, installed}] for the configured models, plus an error string if Ollama is down."""
    try:
        installed, error = installed_models(cfg), None
    except LLMError as exc:
        installed, error = set(), str(exc)
    models = [
        {"label": label, "tag": tag, "installed": _normalise(tag) in installed}
        for label, tag in cfg["OLLAMA_MODELS"]
    ]
    return models, error


def chat(cfg, model, messages):
    """Send a non-streaming chat request and return the reply text."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": cfg["LLM_TEMPERATURE"], "num_ctx": cfg["LLM_NUM_CTX"]},
    }
    try:
        resp = requests.post(f"{cfg['OLLAMA_URL']}/api/chat", json=payload, timeout=cfg["OLLAMA_TIMEOUT"])
    except requests.ConnectionError as exc:
        raise _unavailable(cfg) from exc
    except requests.Timeout as exc:
        raise LLMError(
            f"The model '{model}' did not answer within {cfg['OLLAMA_TIMEOUT']} seconds. "
            "It may be too slow on this hardware; try a smaller model or raise OLLAMA_TIMEOUT."
        ) from exc

    if resp.status_code == 404:
        raise ModelNotInstalled(f"Model '{model}' is not installed in Ollama. Run: ollama pull {model}")
    if not resp.ok:
        try:
            detail = resp.json().get("error", resp.text)
        except ValueError:
            detail = resp.text
        raise LLMError(f"Ollama error ({resp.status_code}) from model '{model}': {detail}")

    content = (resp.json().get("message") or {}).get("content", "").strip()
    if not content:
        raise LLMError(f"The model '{model}' returned an empty answer.")
    return content
