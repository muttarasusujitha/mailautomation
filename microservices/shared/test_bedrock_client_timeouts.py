"""Provider clients built by shared.bedrock_client must have bounded timeouts."""
from types import SimpleNamespace

import pytest

from shared import bedrock_client
from shared.bedrock_client import async_llm_client, llm_timeout_seconds


def test_timeout_defaults_to_60_seconds(monkeypatch):
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert llm_timeout_seconds(SimpleNamespace()) == 60
    assert llm_timeout_seconds(SimpleNamespace(LLM_TIMEOUT_SECONDS=0)) == 60


def test_timeout_reads_settings_then_env(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "30")
    assert llm_timeout_seconds(SimpleNamespace()) == 30
    assert llm_timeout_seconds(SimpleNamespace(LLM_TIMEOUT_SECONDS=45)) == 45


@pytest.mark.parametrize("provider", ["openai", "xai", "aimlapi"])
def test_openai_compatible_clients_default_to_60s_and_one_retry(monkeypatch, provider):
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    client = async_llm_client(SimpleNamespace(
        AI_PROVIDER=provider, OPENAI_API_KEY="k", XAI_API_KEY="k", AIMLAPI_API_KEY="k",
    ))
    assert client.timeout == 60
    assert client.max_retries == 1


def test_caller_can_request_a_longer_timeout():
    client = async_llm_client(SimpleNamespace(AI_PROVIDER="openai", OPENAI_API_KEY="k"),
                              timeout=240, max_retries=1)
    assert client.timeout == 240
    assert client.max_retries == 1


def _capture_boto3(monkeypatch):
    import boto3

    created = []

    def fake_client(service, **kwargs):
        created.append(kwargs)
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setattr(boto3, "client", fake_client)
    return created


def test_bedrock_client_defaults_to_60s_and_one_retry(monkeypatch):
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    created = _capture_boto3(monkeypatch)

    async_llm_client(SimpleNamespace(AI_PROVIDER="bedrock", BEDROCK_REGION="eu-north-1"))

    config = created[0]["config"]
    assert config.read_timeout == 60
    assert config.connect_timeout == 10
    assert config.retries == {"max_attempts": 1, "mode": "standard"}


def test_bedrock_client_honours_caller_timeout(monkeypatch):
    created = _capture_boto3(monkeypatch)

    client = async_llm_client(SimpleNamespace(AI_PROVIDER="bedrock"), timeout=240, max_retries=1)

    assert isinstance(client, bedrock_client.BedrockAsyncClient)
    assert created[0]["config"].read_timeout == 240
