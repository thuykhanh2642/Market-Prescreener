from __future__ import annotations

import json
import os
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

    @field_validator("ollama_url")
    @classmethod
    def require_local_ollama(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.username is not None
            or url.password is not None
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("Use a local Ollama address, such as http://127.0.0.1:11434")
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
