"""Small async OpenAI Responses-compatible wrapper for Amazon Bedrock Converse.

Authentication uses the normal boto3 credential chain (for production, an
instance or task role), so model credentials never enter app environment files.
"""
from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace
from typing import Any


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("input_text") or ""))
        return "\n".join(part for part in parts if part)
    return str(content or "")


class _Responses:
    def __init__(self, owner: "BedrockAsyncClient"):
        self.owner = owner

    async def create(self, *, instructions="", input="", max_output_tokens=2048,
                     max_tokens=None, temperature=0.2, text=None, reasoning=None, **_ignored):
        system = str(instructions or "").strip()
        format_spec = (text or {}).get("format") if isinstance(text, dict) else None
        if isinstance(format_spec, dict) and format_spec.get("schema"):
            system += "\nReturn valid JSON matching this schema exactly:\n" + json.dumps(
                format_spec["schema"], ensure_ascii=False, separators=(",", ":"))
        elif isinstance(format_spec, dict) and format_spec.get("type") in {"json_object", "json_schema"}:
            system += "\nReturn only a valid JSON object, with no Markdown fences or extra text."

        raw_messages = input if isinstance(input, list) else [{"role": "user", "content": input}]
        messages = []
        for item in raw_messages:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "user").lower()
            content = _content_text(item.get("content") or item.get("text"))
            if role == "system":
                system = "\n\n".join(part for part in (system, content) if part)
            elif content.strip() and role in {"user", "assistant"}:
                messages.append({"role": role, "content": [{"text": content}]})
        if not messages:
            messages = [{"role": "user", "content": [{"text": "Continue."}]}]

        request = {
            "modelId": self.owner.model_id,
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": int(max_tokens or max_output_tokens or 2048),
                "temperature": float(temperature),
            },
        }
        if isinstance(format_spec, dict) and format_spec.get("type") == "json_schema" and format_spec.get("schema"):
            request["outputConfig"] = {
                "textFormat": {
                    "type": "json_schema",
                    "structure": {
                        "jsonSchema": {
                            "name": str(format_spec.get("name") or "response"),
                            "description": "Structured application response",
                            "schema": json.dumps(format_spec["schema"], ensure_ascii=False, separators=(",", ":")),
                        }
                    },
                }
            }
            request["additionalModelRequestFields"] = {"text": {"format": {"strict": True}}}
        effort = str((reasoning or {}).get("effort") or "").strip().lower()
        if effort in {"none", "low", "medium", "high", "xhigh", "max"}:
            request.setdefault("additionalModelRequestFields", {})["reasoning"] = {"effort": effort}
        if system:
            request["system"] = [{"text": system}]
        response = await asyncio.to_thread(self.owner.client.converse, **request)
        text_out = "".join(
            str(block.get("text") or "")
            for block in (response.get("output", {}).get("message", {}).get("content", []) or [])
            if isinstance(block, dict)
        )
        return SimpleNamespace(output_text=text_out, usage=response.get("usage", {}), raw=response)


class BedrockAsyncClient:
    """Expose the Responses API shape used by TrainerSync over Bedrock Converse."""

    def __init__(self, *, region=None, model_id=None):
        import boto3

        self.region = region or os.getenv("BEDROCK_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "eu-north-1"
        self.model_id = model_id or os.getenv("BEDROCK_MODEL_ID") or "global.openai.gpt-6-luna"
        self.reasoning_effort = "low"
        self.client = boto3.client("bedrock-runtime", region_name=self.region)
        self.responses = _Responses(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        self.client.close()


def async_llm_client(settings, *, timeout=None, max_retries=None):
    """Return a provider client with the OpenAI Responses interface."""
    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    if provider == "bedrock":
        return BedrockAsyncClient(
            region=getattr(settings, "BEDROCK_REGION", None),
            model_id=getattr(settings, "BEDROCK_MODEL_ID", None),
        )
    from openai import AsyncOpenAI

    if provider == "xai":
        api_key = getattr(settings, "XAI_API_KEY", "")
        base_url = "https://api.x.ai/v1"
    elif provider == "aimlapi":
        api_key = getattr(settings, "AIMLAPI_API_KEY", "")
        base_url = str(getattr(settings, "AIMLAPI_BASE_URL", "https://api.aimlapi.com/v1") or "").strip()
    else:
        api_key = getattr(settings, "OPENAI_API_KEY", "")
        base_url = str(getattr(settings, "OPENAI_API_BASE", "") or "").strip()
    kwargs = {"api_key": str(api_key or "").strip()}
    if base_url:
        kwargs["base_url"] = base_url
    if timeout is not None:
        kwargs["timeout"] = timeout
    if max_retries is not None:
        kwargs["max_retries"] = max_retries
    return AsyncOpenAI(**kwargs)


def llm_model(settings, *, default="gpt-5.5"):
    """Resolve the configured model for OpenAI-compatible providers."""
    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    if provider == "bedrock":
        return getattr(settings, "BEDROCK_MODEL_ID", "global.openai.gpt-6-luna")
    if provider == "xai":
        return getattr(settings, "XAI_MODEL", "grok-4.7")
    if provider == "aimlapi":
        return getattr(settings, "AIMLAPI_MODEL", "") or ""
    return getattr(settings, "OPENAI_MODEL", default) or default
