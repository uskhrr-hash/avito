"""DeepSeek / OpenAI-compatible chat completions (requests).

Ключ: DEEPSEEK_API_KEY / OPENAI_API_KEY / LLM_API_KEY,
либо secrets.local.yaml → deepseek.api_key (как у description_generator на VPS).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import requests

_DOTENV_LOADED = False
_SECRETS_CACHE: Optional[dict[str, Any]] = None


def load_env() -> None:
    """Load .env from package / local_lab / AVITO project root (once)."""
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    _DOTENV_LOADED = True
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    here = Path(__file__).resolve().parent
    parents = [here, here.parent, here.parent.parent]
    for p in parents:
        load_dotenv(p / ".env", override=False)
    # package .env wins if present
    load_dotenv(here / ".env", override=True)


def _candidate_secrets_paths() -> list[Path]:
    here = Path(__file__).resolve().parent
    env_path = (os.environ.get("AVITO_SECRETS") or os.environ.get("SECRETS_FILE") or "").strip()
    out: list[Path] = []
    if env_path:
        out.append(Path(env_path))
    out.extend(
        [
            here.parent / "secrets.local.yaml",  # /opt/avito_tires_parser/ when sandbox lives there
            here.parent / "avito_stock_migrate" / "secrets.local.yaml",
            Path("/opt/avito_tires_parser/secrets.local.yaml"),
        ]
    )
    return out


def _load_secrets_yaml() -> dict[str, Any]:
    global _SECRETS_CACHE
    if _SECRETS_CACHE is not None:
        return _SECRETS_CACHE
    try:
        import yaml
    except ImportError:
        _SECRETS_CACHE = {}
        return _SECRETS_CACHE
    for path in _candidate_secrets_paths():
        if not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except OSError:
            continue
        if isinstance(data, dict) and (data.get("deepseek") or {}).get("api_key"):
            _SECRETS_CACHE = data
            return _SECRETS_CACHE
    _SECRETS_CACHE = {}
    return _SECRETS_CACHE


def _deepseek_from_secrets() -> tuple[str, str, str]:
    """Return (api_key, base_url, model) from secrets.local.yaml or empty key."""
    secrets = _load_secrets_yaml()
    raw = secrets.get("deepseek") or {}
    if not isinstance(raw, dict):
        return "", "https://api.deepseek.com", "deepseek-chat"
    key = str(raw.get("api_key") or "").strip()
    base = str(raw.get("base_url") or "https://api.deepseek.com").strip().rstrip("/")
    model = str(raw.get("model") or "deepseek-chat").strip()
    return key, base, model


def resolve_llm_config() -> tuple[str, str, str]:
    """api_key, base_url, model — env overrides secrets."""
    load_env()
    sec_key, sec_base, sec_model = _deepseek_from_secrets()
    key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("LLM_API_KEY")
        or sec_key
        or ""
    ).strip()
    base = (
        os.environ.get("LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or sec_base
        or "https://api.deepseek.com"
    ).rstrip("/")
    # deepseek_client uses …/chat/completions without forcing /v1
    if base.endswith("/v1"):
        pass
    model = (
        os.environ.get("LLM_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or sec_model
        or "deepseek-chat"
    ).strip()
    return key, base, model


def _require_api_key() -> str:
    key, _, _ = resolve_llm_config()
    if not key:
        raise RuntimeError(
            "Не задан DeepSeek API-ключ. Варианты: DEEPSEEK_API_KEY в .env "
            "или deepseek.api_key в secrets.local.yaml (как на VPS для описаний)."
        )
    return key


def chat_completion(messages: list[dict[str, Any]], *, temperature: float = 0.2) -> str:
    """POST …/chat/completions → assistant content string."""
    api_key, base, model = resolve_llm_config()
    if not api_key:
        raise RuntimeError(
            "Не задан DeepSeek API-ключ. Варианты: DEEPSEEK_API_KEY в .env "
            "или deepseek.api_key в secrets.local.yaml (как на VPS для описаний)."
        )
    url = f"{base}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=90)
    except requests.RequestException as exc:
        raise RuntimeError(f"Ошибка запроса к LLM: {exc}") from exc
    if resp.status_code >= 400:
        # DeepSeek sometimes rejects response_format — retry without it
        if resp.status_code == 400 and "response_format" in (resp.text or ""):
            payload.pop("response_format", None)
            resp = requests.post(url, headers=headers, json=payload, timeout=90)
        if resp.status_code >= 400:
            raise RuntimeError(f"LLM HTTP {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    try:
        msg = data["choices"][0]["message"]
        content = str(msg.get("content") or "").strip()
        if not content:
            # some models put text in reasoning/refusal fields
            content = str(msg.get("reasoning_content") or msg.get("refusal") or "").strip()
        return content
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Неожиданный ответ LLM: {data!r}") from exc
