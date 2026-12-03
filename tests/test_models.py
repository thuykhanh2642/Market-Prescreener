from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import httpx2
import pytest
from streamlit.testing.v1 import AppTest

from market_screener import models
from market_screener.models import ModelListError, available_models, claude_models, openai_models
from market_screener.settings import Provider, Settings
from market_screener.ui import cached_models

SCRIPT = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"


def response(status, payload=None):
    return httpx.Response(status, json=payload or {}, request=httpx.Request("GET", "https://x"))


def test_openai_keeps_chat_models_sorted():
    payload = {
        "data": [
            {"id": "gpt-6.2-sol"},
            {"id": "text-embedding-3-large"},
            {"id": "gpt-4o-realtime-preview"},
            {"id": "o5-mini"},
            {"id": "dall-e-3"},
            {"id": "gpt-4o-mini-tts"},
            {"id": "chatgpt-4o-latest"},
        ]
    }
    seen = {}

    def get(url, headers, timeout):
        seen["auth"] = headers["Authorization"]
        return response(200, payload)

    result = openai_models("sk-test", get=get)
    assert [model for model, _ in result] == ["chatgpt-4o-latest", "gpt-6.2-sol", "o5-mini"]
    assert seen["auth"] == "Bearer sk-test"


@pytest.mark.parametrize(
    "outcome, reason",
    [
        (response(401, {"error": {"message": "Incorrect API key sk-test"}}), "rejected the key"),
        (response(500), "could not list models"),
        (httpx.ConnectTimeout("timed out"), "Could not reach OpenAI"),
    ],
)
def test_openai_errors_are_short_reasons(outcome, reason):
    def get(url, headers, timeout):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with pytest.raises(ModelListError, match=reason) as error:
        openai_models("sk-test", get=get)
    assert "sk-test" not in str(error.value)


class FakeClient:
    def __init__(self, result):
        self.result = result
        self.models = SimpleNamespace(list=self.list)

    def list(self):
        if isinstance(self.result, Exception):
            raise self.result
        return [SimpleNamespace(id=i, display_name=n) for i, n in self.result]


def test_claude_lists_models_with_display_names(monkeypatch):
    rows = [("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5")]
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: FakeClient(rows))
    assert claude_models("sk-ant-test") == rows


def test_claude_errors_are_short_reasons(monkeypatch):
    request = httpx2.Request("GET", "https://api.anthropic.com/v1/models")
    rejected = anthropic.AuthenticationError(
        "invalid x-api-key sk-ant-test",
        response=httpx2.Response(401, request=request),
        body=None,
    )
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: FakeClient(rejected))
    with pytest.raises(ModelListError, match="rejected the key") as error:
        claude_models("sk-ant-test")
    assert "sk-ant-test" not in str(error.value)


def test_cloud_provider_without_key_asks_for_one():
    with pytest.raises(ModelListError, match="Save your key"):
        available_models(Provider.ANTHROPIC, Settings(), None)


def connections_app(tmp_path, monkeypatch, listing):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("market_screener.ui.saved_key", lambda account: None)
    monkeypatch.setattr("market_screener.ui.available_models", listing)
    cached_models.clear()  # Streamlit's cache outlives a single AppTest run
    app = AppTest.from_file(SCRIPT).run()
    return app.switch_page("views/connections.py").run()


def test_connections_offers_installed_ollama_models(tmp_path, monkeypatch):
    installed = [("llama4:8b", "llama4:8b"), ("qwen3.5-9b-lms:latest", "qwen3.5-9b-lms:latest")]
    app = connections_app(tmp_path, monkeypatch, lambda provider, settings, key: installed)
    assert not app.exception
    model = next(box for box in app.selectbox if box.label == "Model")
    assert model.options == ["llama4:8b", "qwen3.5-9b-lms:latest"]
    assert not [box for box in app.text_input if box.label == "Model name"]


def test_connections_falls_back_to_typing_when_models_cannot_be_listed(tmp_path, monkeypatch):
    def listing(provider, settings, key):
        raise models.ModelListError("Could not reach Ollama. Start Ollama and check its address.")

    app = connections_app(tmp_path, monkeypatch, listing)
    assert not app.exception
    assert any("Could not reach Ollama" in item.value for item in app.info)
    assert [box.value for box in app.text_input if box.label == "Model name"] == ["qwen3.5:9b"]


def test_connections_will_not_save_an_unsupported_provider(tmp_path, monkeypatch):
    app = connections_app(tmp_path, monkeypatch, lambda provider, settings, key: [])
    app.selectbox[0].set_value("Claude API").run()
    assert not app.exception
    assert not [b for b in app.button if b.label == "Save connection"]
    assert any("can't use Claude API yet" in item.value for item in app.info)
    assert any(field.label == "Claude API key" for field in app.text_input)  # key still storable


def test_saving_a_listed_model_clears_the_not_in_list_note(tmp_path, monkeypatch):
    installed = [("llama4:8b", "llama4:8b")]  # the default model is not installed
    app = connections_app(tmp_path, monkeypatch, lambda provider, settings, key: installed)
    note = "The saved model, qwen3.5:9b, is not in this list. Pick one and save."
    assert note in [item.value for item in app.caption]
    next(b for b in app.button if b.label == "Save connection").click().run()
    assert not app.exception
    assert note not in [item.value for item in app.caption]
    assert [item.value for item in app.success] == ["Connection settings saved."]
