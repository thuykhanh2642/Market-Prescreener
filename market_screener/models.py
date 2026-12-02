"""Which models each provider offers, for the model dropdown on the Connections page.

Listing models makes a read-only request: to the local Ollama server, or to Anthropic or
OpenAI with the user's own key. Errors become a short reason; provider error bodies are
never shown, because they can echo request details.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

from market_screener.diagnostics import local_models
from market_screener.settings import Provider, Settings

OPENAI_MODELS_URL = "https://api.openai.com/v1/models"
# OpenAI lists every model the key can reach; keep the ones that can write text replies.
OPENAI_CHAT_PREFIXES = ("gpt-", "o1", "o3", "o4", "o5", "chatgpt-")
OPENAI_NOT_CHAT = ("audio", "realtime", "tts", "transcribe", "image", "embedding", "search")


class ModelListError(Exception):
    """A short, user-facing reason the model list could not be loaded."""


def ollama_models(settings: Settings) -> list[tuple[str, str]]:
    try:
        names = local_models(settings)
    except Exception as exc:
        raise ModelListError("Could not reach Ollama. Start Ollama and check its address.") from exc
    return [(name, name) for name in sorted(names)]


def claude_models(api_key: str) -> list[tuple[str, str]]:
    """(model id, display name) for every model the key can use, newest first."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, max_retries=1, timeout=15.0)
    try:
        return [(model.id, model.display_name) for model in client.models.list()]
    except anthropic.AuthenticationError as exc:
        raise ModelListError("Anthropic rejected the key. Check it and save it again.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise ModelListError("This key is not allowed to list models.") from exc
    except anthropic.APIConnectionError as exc:
        raise ModelListError("Could not reach Anthropic. Check your internet connection.") from exc
    except anthropic.APIStatusError as exc:
        raise ModelListError("Anthropic could not list models right now.") from exc


def openai_models(
    api_key: str, get: Callable[..., httpx.Response] | None = None
) -> list[tuple[str, str]]:
    """(model id, model id) for chat-capable models the key can use, sorted by name."""
    get = get or httpx.get
    try:
        response = get(
            OPENAI_MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=15.0
        )
    except httpx.HTTPError as exc:
        raise ModelListError("Could not reach OpenAI. Check your internet connection.") from exc
    if response.status_code == 401:
        raise ModelListError("OpenAI rejected the key. Check it and save it again.")
    if response.status_code != 200:
        raise ModelListError("OpenAI could not list models right now.")
    try:
        ids = [item["id"] for item in response.json().get("data", []) if "id" in item]
    except (ValueError, AttributeError, TypeError) as exc:
        raise ModelListError("OpenAI returned an unexpected model list.") from exc
    chat = [
        model
        for model in ids
        if model.startswith(OPENAI_CHAT_PREFIXES)
        and not any(word in model for word in OPENAI_NOT_CHAT)
    ]
    return [(model, model) for model in sorted(chat)]


def available_models(
    provider: Provider, settings: Settings, api_key: str | None
) -> list[tuple[str, str]]:
    """Models to offer for a provider. Raises ModelListError with a reason to show."""
    if provider == Provider.OLLAMA:
        return ollama_models(settings)
    if not api_key:
        raise ModelListError("Save your key above to choose from your account's models.")
    if provider == Provider.ANTHROPIC:
        return claude_models(api_key)
    return openai_models(api_key)
