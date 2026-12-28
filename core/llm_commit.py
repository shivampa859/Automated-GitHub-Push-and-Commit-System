"""Optional LLM-based descriptive commit message generator with safe fallback."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

import keyring

from core.auth import SERVICE_NAME
from core.db import Database

AI_KEY_ENTRY = "ai_commit_api_key"
DEFAULT_PROVIDER = "Gemini"
DEFAULT_MODELS = {
    "Gemini": "gemini-flash-lite-latest",
    "OpenAI": "gpt-4o-mini",
}


def save_ai_api_key(api_key: str) -> None:
    """Persist the LLM API key securely in Windows Credential Manager."""
    keyring.set_password(SERVICE_NAME, AI_KEY_ENTRY, api_key.strip())


def get_ai_api_key() -> str | None:
    """Retrieve the stored LLM API key, or None if unavailable."""
    try:
        return keyring.get_password(SERVICE_NAME, AI_KEY_ENTRY)
    except Exception:
        return None


def clear_ai_api_key() -> None:
    """Remove the stored LLM API key."""
    try:
        keyring.delete_password(SERVICE_NAME, AI_KEY_ENTRY)
    except keyring.errors.PasswordDeleteError:
        pass
    except Exception:
        pass


def get_ai_settings(db: Database | None = None) -> dict[str, Any]:
    """Read AI commit settings from SQLite."""
    database = db or Database()
    enabled = database.get_setting("ai_commit_enabled", "0") == "1"
    provider = database.get_setting("ai_commit_provider", DEFAULT_PROVIDER) or DEFAULT_PROVIDER
    default_model = DEFAULT_MODELS.get(provider, DEFAULT_MODELS[DEFAULT_PROVIDER])
    model = database.get_setting("ai_commit_model", default_model) or default_model
    return {
        "enabled": enabled,
        "provider": provider,
        "model": model,
    }


def save_ai_settings(
    enabled: bool, provider: str, model: str, db: Database | None = None
) -> None:
    """Persist AI commit settings in SQLite."""
    database = db or Database()
    database.set_setting("ai_commit_enabled", "1" if enabled else "0")
    database.set_setting("ai_commit_provider", provider.strip() or DEFAULT_PROVIDER)
    database.set_setting(
        "ai_commit_model",
        model.strip() or DEFAULT_MODELS.get(provider, DEFAULT_MODELS[DEFAULT_PROVIDER]),
    )


def _clean_title(raw: str) -> str:
    line = raw.strip().splitlines()[0] if raw.strip() else ""
    line = line.strip("`\"' ").rstrip(".")
    if len(line) > 72:
        line = line[:69].rstrip() + "..."
    return line


def _call_gemini(api_key: str, model: str, prompt: str, timeout: int = 20) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 60},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates") or []
    parts = candidates[0]["content"]["parts"] if candidates else []
    text = parts[0].get("text", "") if parts else ""
    return _clean_title(text)


def _call_openai(api_key: str, model: str, prompt: str, timeout: int = 20) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "Write a concise Git commit title (max 10 words, imperative mood, no quotes).",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 50,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    text = choices[0]["message"]["content"] if choices else ""
    return _clean_title(text)


def generate_commit_message(
    diff_summary: str, fallback_msg: str, db: Database | None = None
) -> str:
    """Generate a short descriptive commit title via LLM, falling back safely."""
    try:
        settings = get_ai_settings(db)
        if not settings["enabled"]:
            return fallback_msg

        api_key = get_ai_api_key()
        if not api_key:
            return fallback_msg

        trimmed_diff = diff_summary.strip()[:3500]
        if not trimmed_diff:
            return fallback_msg

        prompt = (
            "Summarize the following Git changes into one concise commit title "
            "(5 to 10 words, imperative mood, plain text only, no quotes):\n\n"
            f"{trimmed_diff}"
        )

        provider = settings["provider"]
        model = settings["model"]
        if provider == "OpenAI":
            title = _call_openai(api_key, model, prompt)
        else:
            try:
                title = _call_gemini(api_key, model, prompt)
            except urllib.error.HTTPError as exc:
                if exc.code == 404 and model != DEFAULT_MODELS["Gemini"]:
                    title = _call_gemini(api_key, DEFAULT_MODELS["Gemini"], prompt)
                else:
                    raise

        return title or fallback_msg
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError, ValueError):
        return fallback_msg
    except Exception:
        return fallback_msg
