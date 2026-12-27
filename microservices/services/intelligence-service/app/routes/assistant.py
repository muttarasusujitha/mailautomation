"""AI assistant chat — conversational interface backed by Anthropic/Gemini."""
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db
from app.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)


class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    context: Optional[Dict[str, Any]] = None
    system_prompt: Optional[str] = None
    max_tokens: int = 1000
    temperature: float = 0.7



def _clean_messages(messages: List[ChatMessage]) -> List[Dict[str, str]]:
    cleaned = []
    for m in messages:
        role = m.role
        content = m.content.strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if not cleaned and role != "user":
            continue
        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] += f"\n\n{content}"
        else:
            cleaned.append({"role": role, "content": content})
    return cleaned[-12:]


async def _call_anthropic(messages: List[Dict], system: str, settings, max_tokens: int, temperature: float) -> str:
    import anthropic
    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY.strip())
    request = dict(
        model=settings.ANTHROPIC_MODEL,
        max_tokens=max_tokens,
        system=system or "You are TrainerSync AI — a helpful training coordination assistant.",
        messages=messages,
    )
    try:
        resp = await client.messages.create(temperature=temperature, **request)
    except TypeError as exc:
        # Some SDK builds and proxy-backed models reject sampling parameters.
        if "temperature" not in str(exc):
            raise
        resp = await client.messages.create(**request)
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()


async def _call_gemini(messages: List[Dict], system: str, settings, max_tokens: int, temperature: float) -> str:
    import google.generativeai as genai
    genai.configure(api_key=settings.GEMINI_API_KEY.strip())
    model = genai.GenerativeModel(
        settings.GEMINI_MODEL,
        generation_config={"temperature": temperature, "max_output_tokens": max_tokens},
        system_instruction=system or "You are TrainerSync AI — a helpful training coordination assistant.",
    )
    import asyncio
    history = [{"role": m["role"], "parts": [m["content"]]} for m in messages[:-1]]
    last = messages[-1]["content"]
    chat = model.start_chat(history=history)
    resp = await asyncio.get_event_loop().run_in_executor(None, lambda: chat.send_message(last))
    return resp.text.strip()


async def _call_openai(messages: List[Dict], system: str, settings, max_tokens: int) -> str:
    from shared.bedrock_client import async_llm_client, llm_model
    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    async with async_llm_client(settings) as client:
        response = await client.responses.create(
            model=llm_model(settings),
            instructions=system or "You are TrainerSync AI, a helpful training coordination assistant.",
            input=messages,
            reasoning={"effort": "low"},
            text={"verbosity": "low"},
            max_output_tokens=max_tokens,
            temperature=0.3,
        )
    return (response.output_text or "").strip()


async def _call_ollama(
    messages: List[Dict], system: str, settings, max_tokens: int, temperature: float, url: str = ""
) -> str:
    import httpx

    prompt = "\n\n".join(
        f"{message['role'].capitalize()}: {message['content']}" for message in messages
    ) + "\n\nAssistant:"
    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(
            (url or settings.OLLAMA_URL).strip(),
            json={
                "model": settings.OLLAMA_MODEL,
                "system": system,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "options": {
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
            },
        )
    response.raise_for_status()
    result = response.json().get("response")
    if not isinstance(result, str) or not result.strip():
        raise ValueError("Ollama returned an empty or invalid response")
    return result.strip()


DEFAULT_OLLAMA_URL = "http://host.docker.internal:11434/api/generate"


def ollama_only_mode(settings) -> bool:
    return str(getattr(settings, "AI_PROVIDER", "openai") or "").strip().lower() == "ollama"


def ollama_endpoint(settings) -> str:
    url = str(getattr(settings, "OLLAMA_URL", "") or "").strip()
    return url or (DEFAULT_OLLAMA_URL if ollama_only_mode(settings) else "")


@router.post("/chat")
async def assistant_chat(payload: ChatRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    settings = get_settings()
    messages = _clean_messages(payload.messages)
    if not messages:
        raise HTTPException(400, "At least one user message is required")

    ctx = payload.context or {}
    ctx_lines = "\n".join(f"- {k}: {v}" for k, v in ctx.items() if v)
    system = payload.system_prompt or (
        "You are TrainerSync AI, an expert training coordination assistant.\n"
        "Help with trainer matching, requirement analysis, email drafting, and pipeline decisions.\n"
        + (f"\nContext:\n{ctx_lines}" if ctx_lines else "")
    )

    reply = ""
    error = ""
    # Prefer Ollama when configured, followed by the cloud providers.
    ollama_only = ollama_only_mode(settings)
    ollama_url = ollama_endpoint(settings)
    if ollama_url:
        try:
            reply = await _call_ollama(
                messages, system, settings, payload.max_tokens, payload.temperature, ollama_url
            )
        except Exception as exc:
            logger.warning("Ollama failed%s: %s: %s", "" if ollama_only else ", trying cloud providers", type(exc).__name__, exc)
            error = str(exc)

    # Gemini can be selected explicitly for production drafting. Other
    # providers stay available as fallbacks if it is temporarily unavailable.
    if not reply and not ollama_only and str(getattr(settings, "AI_PROVIDER", "") or "").strip().lower() == "gemini" and settings.GEMINI_API_KEY.strip():
        try:
            reply = await _call_gemini(messages, system, settings, payload.max_tokens, payload.temperature)
            error = ""
        except Exception as exc:
            logger.warning("Gemini failed, trying configured fallbacks: %s", exc)
            error = str(exc)

    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    provider_key = settings.XAI_API_KEY.strip() if provider == "xai" else settings.OPENAI_API_KEY.strip()
    if not reply and not ollama_only and (provider == "bedrock" or provider_key):
        try:
            reply = await _call_openai(messages, system, settings, payload.max_tokens)
        except Exception as exc:
            logger.warning("Configured AI provider failed, trying Anthropic/Gemini: %s", exc)
            error = str(exc)

    if not reply and not ollama_only and settings.ANTHROPIC_API_KEY.strip():
        try:
            reply = await _call_anthropic(messages, system, settings, payload.max_tokens, payload.temperature)
        except Exception as exc:
            logger.warning("Anthropic failed, trying Gemini: %s", exc)
            error = str(exc)

    if not reply and not ollama_only and settings.GEMINI_API_KEY.strip():
        try:
            reply = await _call_gemini(messages, system, settings, payload.max_tokens, payload.temperature)
            error = ""
        except Exception as exc:
            logger.error("Gemini also failed: %s", exc)
            error = str(exc)

    if not reply:
        return {
            "success": False,
            "reply": (
                "AI is unavailable. Check that Ollama is running, reachable at OLLAMA_URL, and has the OLLAMA_MODEL pulled."
                if ollama_only else
                "AI is unavailable. Check the configured Ollama, OpenAI, Anthropic or Gemini provider and try again."
            ),
            "error": "ai_provider_unavailable",
            "messages": messages,
        }

    return {
        "success": True,
        "reply": reply,
        "error": None,
        "messages": messages + [{"role": "assistant", "content": reply}],
    }
