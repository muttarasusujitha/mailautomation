"""LLM calls must use the single Gemini helper and bounded provider timeouts."""
import asyncio
import inspect
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app import config
from app.routes import inbox_actions


def install_fake_genai(monkeypatch, generate):
    configs = []

    class FakeAioModels:
        async def generate_content(self, model, contents, config):
            configs.append(config)
            return await generate(model, contents, config)

    class FakeClient:
        def __init__(self, api_key):
            self.aio = SimpleNamespace(models=FakeAioModels())
            self.models = SimpleNamespace(list=lambda: [])

    google_module = ModuleType("google")
    google_module.__path__ = []
    genai_module = ModuleType("google.genai")
    genai_module.Client = FakeClient
    types_module = ModuleType("google.genai.types")
    types_module.GenerateContentConfig = lambda **kwargs: kwargs
    google_module.genai = genai_module
    genai_module.types = types_module
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)
    monkeypatch.setitem(sys.modules, "google.genai.types", types_module)
    return configs


def use_settings(monkeypatch, **values):
    cfg = SimpleNamespace(GEMINI_API_KEY="test-key", GEMINI_MODEL="gemini-test", **values)
    monkeypatch.setattr(config, "get_settings", lambda: cfg)
    return cfg


def test_single_gemini_helper_accepts_llm_json_arguments():
    params = inspect.signature(inbox_actions._gemini_email_draft).parameters
    assert {"temperature", "max_output_tokens", "json_output"} <= set(params)
    source = Path(inbox_actions.__file__).read_text(encoding="utf-8")
    assert source.count("async def _gemini_email_draft(") == 1


def test_llm_json_with_gemini_returns_json(monkeypatch):
    use_settings(monkeypatch, AI_PROVIDER="gemini")

    async def generate(model, contents, config):
        assert "JSON schema" in contents
        return SimpleNamespace(text='{"technology": "AWS"}')

    configs = install_fake_genai(monkeypatch, generate)

    raw, provider = asyncio.run(inbox_actions._llm_json("system", "prompt", {"type": "object"}))

    assert provider == "gemini"
    assert json.loads(raw) == {"technology": "AWS"}
    assert configs == [{"temperature": 0, "max_output_tokens": 2000, "response_mime_type": "application/json"}]


def test_gemini_call_is_bounded_by_configured_timeout(monkeypatch):
    use_settings(monkeypatch, AI_PROVIDER="gemini", LLM_TIMEOUT_SECONDS=0.05)

    async def generate(model, contents, config):
        await asyncio.sleep(5)

    install_fake_genai(monkeypatch, generate)

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(inbox_actions._llm_json("system", "prompt", {"type": "object"}))


def test_anthropic_client_uses_default_timeout_and_one_retry(monkeypatch):
    use_settings(monkeypatch, AI_PROVIDER="anthropic", ANTHROPIC_API_KEY="key", ANTHROPIC_MODEL="claude-test")
    created = []

    class FakeMessages:
        async def create(self, **kwargs):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="{}")])

    def fake_client(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(messages=FakeMessages())

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(AsyncAnthropic=fake_client))

    raw, provider = asyncio.run(inbox_actions._llm_json("system", "prompt", {"type": "object"}))

    assert (raw, provider) == ("{}", "anthropic")
    assert created[0]["timeout"] == 60
    assert created[0]["max_retries"] == 1


def test_email_settings_default_llm_timeout_is_60_seconds():
    assert config.Settings.model_fields["LLM_TIMEOUT_SECONDS"].default == 60


def test_openai_compatible_client_gets_settings_timeout():
    from shared.bedrock_client import async_llm_client

    client = async_llm_client(SimpleNamespace(AI_PROVIDER="openai", OPENAI_API_KEY="k", LLM_TIMEOUT_SECONDS=45))

    assert client.timeout == 45
    assert client.max_retries == 1
