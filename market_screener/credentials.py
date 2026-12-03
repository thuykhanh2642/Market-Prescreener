"""Native credential storage, or the environment on a server; never plaintext app files.

On Windows and macOS keys live in the system credential store. A container on a NAS has
no credential store, so there keys come from environment variables set in the container's
settings (see docs/synology.md). An environment key also wins on a desktop, as an override.
"""

from __future__ import annotations

import os
import sys

SERVICE = "MarketScreener"
ACCOUNTS = {"Claude API", "OpenAI API", "Firecrawl"}
ENVIRONMENT_NAMES = {
    "Claude API": "MARKET_SCREENER_CLAUDE_KEY",
    "OpenAI API": "MARKET_SCREENER_OPENAI_KEY",
    "Firecrawl": "MARKET_SCREENER_FIRECRAWL_KEY",
}


class CredentialError(Exception):
    pass


def secure_storage() -> bool:
    """Whether keys can be saved in a system credential store here."""
    return sys.platform in {"win32", "darwin"}


def environment_key(account: str) -> str | None:
    if account not in ACCOUNTS:
        raise ValueError("Unknown credential account")
    return os.environ.get(ENVIRONMENT_NAMES[account], "").strip() or None


def _backend():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    raise CredentialError("Secure storage is unavailable. Use a key for this session instead.")


def saved_key(account: str) -> str | None:
    """The environment's key, else the credential store's, else None."""
    from_environment = environment_key(account)
    if from_environment or not secure_storage():
        return from_environment
    try:
        return _backend().get_password(SERVICE, account)
    except Exception as exc:
        raise CredentialError("Could not read the system credential store.") from exc


def remember_key(account: str, secret: str) -> None:
    if account not in ACCOUNTS or not secret.strip() or len(secret) > 4096:
        raise ValueError("Enter a valid API key")
    try:
        _backend().set_password(SERVICE, account, secret.strip())
    except Exception as exc:
        raise CredentialError(
            "Could not save the key securely. Use it for this session instead."
        ) from exc


def forget_key(account: str) -> None:
    if account not in ACCOUNTS:
        raise ValueError("Unknown credential account")
    try:
        backend = _backend()
        if backend.get_password(SERVICE, account) is not None:
            backend.delete_password(SERVICE, account)
    except Exception as exc:
        raise CredentialError("Could not remove the saved key.") from exc
