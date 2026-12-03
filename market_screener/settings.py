from __future__ import annotations

import ipaddress
import json
import os
import re
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from platformdirs import user_data_path
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Provider(StrEnum):
    OLLAMA = "Ollama"
    ANTHROPIC = "Claude API"
    OPENAI = "OpenAI API"


DEFAULT_MODELS = {
    Provider.OLLAMA: "qwen3.5:9b",
    Provider.ANTHROPIC: "claude-opus-5-5",
    Provider.OPENAI: "gpt-6.2-sol",
}


TAILSCALE = ipaddress.ip_network("100.64.0.0/10")  # also carrier-grade NAT
HOME_NETWORK_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".ts.net")


def home_network_host(host: str | None) -> bool:
    """This computer or one on the home network; never the internet or cloud metadata.

    Write-up prompts go to Ollama, so it must not be reachable at a public address. Link-local
    addresses (169.254.x.x) are excluded because cloud metadata services live there.
    """
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        name = host.lower().rstrip(".")
        if re.fullmatch(r"0x[0-9a-f]+|[0-9]+", name):
            # Resolvers read 134744072 or 0x08080808 as an IP address (here 8.8.8.8).
            return False
        return name == "localhost" or "." not in name or name.endswith(HOME_NETWORK_SUFFIXES)
    if address.is_unspecified or address.is_link_local:
        return False
    return address.is_loopback or address.is_private or address in TAILSCALE


WATCHLIST_LIMIT = 30
TICKER = re.compile(r"[A-Z][A-Z0-9]{0,9}(-[A-Z0-9]{1,3})?")


def ticker(text: str) -> str:
    """'brk.b' or '$aapl' -> 'BRK-B' / 'AAPL' (Yahoo Finance spelling), else ValueError."""
    symbol = text.strip().lstrip("$").upper().replace(".", "-")
    if not TICKER.fullmatch(symbol):
        raise ValueError(f"{text.strip()!r} is not a ticker symbol")
    return symbol


def hosted() -> bool:
    """Whether the app runs on a server, such as a NAS container, rather than a desktop."""
    return os.environ.get("MARKET_SCREENER_HOSTED") == "1"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    provider: Provider = Provider.OLLAMA
    model: str = Field(default="qwen3.5:9b", min_length=1, max_length=100, pattern=r"^[\w.:/-]+$")
    ollama_url: str = "http://127.0.0.1:11434"
    minimum_gap: float = Field(default=5.0, ge=0, le=1000, allow_inf_nan=False)
    maximum_candidates: int = Field(default=20, ge=1, le=100)
    minimum_price: float = Field(default=1.0, ge=0, le=10_000, allow_inf_nan=False)
    minimum_average_volume: int = Field(default=100_000, ge=0, le=1_000_000_000)
    web_search_max_credits: int = Field(default=20, ge=0, le=1_000)  # per scan
    write_ups: bool = True  # research the movers after each scan
    freshness_minutes: int = Field(default=5, ge=1, le=60)
    news_lookback_hours: int = Field(default=24, ge=1, le=168)
    # Always checked in every scan; they count as movers whenever they gap enough.
    watchlist: list[str] = Field(default_factory=list, max_length=WATCHLIST_LIMIT)

    @field_validator("watchlist", mode="before")
    @classmethod
    def normalize_watchlist(cls, value):
        if not isinstance(value, list):
            return value
        return list(dict.fromkeys(ticker(str(item)) for item in value))

    @field_validator("ollama_url")
    @classmethod
    def require_home_network_ollama(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or not home_network_host(url.hostname)
            or url.username is not None
            or url.password is not None
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "Use an Ollama address on this computer or your home network, "
                "such as http://127.0.0.1:11434"
            )
        _ = url.port  # Reject malformed port numbers, too.
        return value.rstrip("/")


def data_directory() -> Path:
    override = os.environ.get("MARKET_SCREENER_DATA_DIR")
    return (
        Path(override).expanduser().resolve()
        if override
        else user_data_path("MarketScreener", appauthor=False)
    )


def load_settings(directory: Path | None = None) -> Settings:
    path = (directory or data_directory()) / "settings.json"
    return Settings.model_validate_json(path.read_text("utf-8")) if path.exists() else Settings()


def save_settings(settings: Settings, directory: Path | None = None) -> None:
    folder = directory or data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    # A failed write leaves the previous valid settings intact.
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as file:
        pending = Path(file.name)
    try:
        with pending.open("w", encoding="utf-8") as file:
            json.dump(settings.model_dump(mode="json"), file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        pending.replace(folder / "settings.json")
    except BaseException:
        pending.unlink(missing_ok=True)
        raise
