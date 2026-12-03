"""
OpenAI Provider for Lead Qualification & Autonomous Agent Tool Calling.
Remains a design-only fallback provider (disabled in production until live verification
and explicit user approval; tested via HTTP Mock only; live status: NOT VERIFIED).
NEVER silently falls back to MockProvider in production.
"""

import json
import time
import uuid
import logging
import httpx
from typing import Any, Dict, List, Optional

from app.providers.base import BaseLLMProvider, ProviderError
from app.providers.mock_provider import MockProvider
from app.prompts import SYSTEM_PROMPT, get_qualification_prompt
from app.schemas import (
    LeadQualificationResult,
    LLMResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)

logger = logging.getLogger("LeadQualification.OpenAIProvider")


def _convert_tools_to_openai(tools: List[ToolSpec]) -> List[Dict[str, Any]]:
    result = []
    for t in tools:
        result.append({
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters_schema or {"type": "object", "properties": {}},
            },
        })
    return result


def _convert_messages_to_openai(messages: List[Dict[str, Any]], system_prompt: str) -> List[Dict[str, Any]]:
    formatted: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in messages:
        role = msg.get("role", "user")
        if role == "user":
            formatted.append({"role": "user", "content": str(msg.get("content", ""))})
        elif role == "assistant":
            entry: Dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
            if msg.get("tool_calls"):
                entry["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc.get("arguments", {})),
                        },
                    }
                    for tc in msg["tool_calls"]
                ]
            formatted.append(entry)
        elif role == "tool":
            formatted.append({
                "role": "tool",
                "tool_call_id": msg.get("tool_call_id", ""),
                "name": msg.get("tool_name", ""),
                "content": json.dumps(msg.get("content", {})),
            })
    return formatted


def _extract_openai_usage(data: Dict[str, Any]) -> TokenUsage:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return TokenUsage(usage_available=False)
    prompt_t = usage.get("prompt_tokens")
    comp_t = usage.get("completion_tokens")
    total_t = usage.get("total_tokens")
    available = any(v is not None for v in (prompt_t, comp_t, total_t))
    return TokenUsage(
        prompt_tokens=prompt_t,
        completion_tokens=comp_t,
        total_tokens=total_t,
        usage_available=available,
    )


class OpenAIProvider(BaseLLMProvider):
    """OpenAI REST API provider adapter (design fallback; HTTP Mock tested only)."""

    def __init__(
        self,
        api_key: str,
        model_name: str = "gpt-4o-mini",
        allow_mock_fallback: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
        base_url: str = "https://api.openai.com/v1/chat/completions",
    ):
        super().__init__(provider_name=f"openai ({model_name})", is_mock=False)
        self.api_key = api_key
        self.model_name = model_name
        self.allow_mock_fallback = allow_mock_fallback
        self._http_client = http_client
        self.base_url = base_url
        self.fallback = MockProvider()

    async def _post_chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.api_key:
            raise ProviderError(
                provider="openai",
                message="OPENAI_API_KEY is not configured.",
                status_code=401,
                retryable=False,
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            if self._http_client is not None:
                resp = await self._http_client.post(self.base_url, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(self.base_url, headers=headers, json=payload)

            if resp.status_code in (401, 403):
                raise ProviderError(
                    provider="openai",
                    message=f"Authentication/permission failure (HTTP {resp.status_code}).",
                    status_code=resp.status_code,
                    retryable=False,
                )
            if resp.status_code == 429:
                raise ProviderError(
                    provider="openai",
                    message="Rate limit exceeded (HTTP 429).",
                    status_code=429,
                    retryable=True,
                )
            if resp.status_code >= 400:
                raise ProviderError(
                    provider="openai",
                    message=f"OpenAI API error (HTTP {resp.status_code}).",
                    status_code=resp.status_code,
                    retryable=resp.status_code >= 500,
                )
            return resp.json()
        except ProviderError:
            raise
        except httpx.HTTPError as e:
            raise ProviderError(
                provider="openai",
                message=f"HTTP transport error ({type(e).__name__}).",
                retryable=True,
            ) from e

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": _convert_messages_to_openai(messages, system_prompt),
            "temperature": 0.2,
            "max_tokens": max_output_tokens,
        }
        if tools:
            payload["tools"] = _convert_tools_to_openai(tools)
            payload["tool_choice"] = "auto"

        data = await self._post_chat(payload)
        usage = _extract_openai_usage(data)

        choices = data.get("choices", [])
        if not choices:
            raise ProviderError(provider="openai", message="No choices returned by OpenAI API.")

        choice = choices[0]
        msg = choice.get("message", {})
        tool_calls: List[ToolCall] = []
        for raw_tc in msg.get("tool_calls") or []:
            fn = raw_tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            tool_calls.append(
                ToolCall(
                    id=raw_tc.get("id") or f"tc_{uuid.uuid4().hex[:8]}",
                    name=fn.get("name", ""),
                    arguments=parsed_args,
                )
            )

        return LLMResponse(
            content=msg.get("content"),
            tool_calls=tool_calls,
            usage=usage,
            provider="openai",
            model=self.model_name,
            is_mock=False,
            finish_reason=choice.get("finish_reason"),
        )

    async def qualify_lead(
        self,
        message: str,
        channel: str = "Website Contact Form",
    ) -> LeadQualificationResult:
        start_time = time.perf_counter()
        user_prompt = get_qualification_prompt(message, channel)
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }

        try:
            data = await self._post_chat(payload)
            content = data["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            result = LeadQualificationResult.model_validate(parsed)
            result.ai_provider = self.provider_name
            result.processing_time_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return result
        except Exception as exc:
            if self.allow_mock_fallback:
                res = await self.fallback.qualify_lead(message, channel)
                res.ai_provider = "mock-fallback (explicitly allowed in local dev)"
                return res
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(
                provider="openai",
                message=f"OpenAI response validation failed ({type(exc).__name__}).",
            ) from exc
