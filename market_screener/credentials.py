"""Native credential storage only; never fall back to plaintext files."""

from __future__ import annotations

import sys

SERVICE = "MarketScreener"
ACCOUNTS = {"Claude API", "OpenAI API", "Firecrawl"}


class CredentialError(Exception):
    pass


def _backend():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    raise CredentialError("Secure storage is unavailable. Use a key for this session instead.")


def saved_key(account: str) -> str | None:
    if account not in ACCOUNTS:
        raise ValueError("Unknown credential account")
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
