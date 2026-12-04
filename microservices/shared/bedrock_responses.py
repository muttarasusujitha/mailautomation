"""Small OpenAI Responses-compatible adapter for GPT models on Bedrock.

Uses the service's AWS identity (for example, the EC2 instance role), so model
calls do not need a separate OpenAI key or a Bedrock bearer API key.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any


class BedrockResponses:
    def __init__(self, region: str, timeout_seconds: int = 240):
        import boto3
        from botocore.config import Config

        self.client = boto3.client(
            "bedrock-runtime",
            region_name=region,
            config=Config(connect_timeout=10, read_timeout=timeout_seconds, retries={"max_attempts": 2}),
        )

    async def create(
        self,
        *,
        model: str,
        input: str,
        instructions: str = "",
        max_output_tokens: int = 4000,
        text: dict | None = None,
        reasoning: dict | None = None,
        **_options: Any,
    ):
        request: dict[str, Any] = {
            "modelId": model,
            "messages": [{"role": "user", "content": [{"text": str(input)}]}],
            "inferenceConfig": {"maxTokens": max(1, int(max_output_tokens))},
        }
        if instructions:
            request["system"] = [{"text": instructions}]

        effort = str((reasoning or {}).get("effort") or "").strip().lower()
        if effort in {"none", "low", "medium", "high", "xhigh", "max"}:
            request["additionalModelRequestFields"] = {"reasoning": {"effort": effort}}

        fmt = (text or {}).get("format") or {}
        if fmt.get("type") == "json_schema":
            schema = fmt.get("schema") or {}
            request["outputConfig"] = {
                "textFormat": {
                    "type": "json_schema",
                    "structure": {
                        "jsonSchema": {
                            "name": str(fmt.get("name") or "response"),
                            "description": "Structured model response",
                            "schema": json.dumps(schema),
                        }
                    },
                }
            }
            additional = request.setdefault("additionalModelRequestFields", {})
            additional.setdefault("text", {})["format"] = {"strict": True}

        result = await asyncio.to_thread(self.client.converse, **request)
        blocks = result.get("output", {}).get("message", {}).get("content", [])
        output_text = "".join(str(block.get("text") or "") for block in blocks if isinstance(block, dict))
        if not output_text.strip():
            raise ValueError("Amazon Bedrock returned an empty response")
        return SimpleNamespace(output_text=output_text)


class BedrockResponsesClient:
    def __init__(self, region: str, timeout_seconds: int = 240):
        self.responses = BedrockResponses(region=region, timeout_seconds=timeout_seconds)
        self.reasoning_effort = "low"


def get_bedrock_responses_client(settings, timeout_seconds: int = 240) -> BedrockResponsesClient:
    region = (
        str(getattr(settings, "AWS_REGION", "") or "").strip()
        or str(getattr(settings, "AWS_DEFAULT_REGION", "") or "").strip()
        or "eu-north-1"
    )
    return BedrockResponsesClient(region=region, timeout_seconds=timeout_seconds)


def bedrock_model_id(settings) -> str:
    return str(
        getattr(settings, "BEDROCK_MODEL_ID", "") or "global.openai.gpt-6-luna"
    ).strip()
