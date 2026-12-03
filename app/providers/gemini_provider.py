"""
Google Gemini Provider for Lead Qualification & Autonomous Agent Tool Calling.
Uses lightweight async HTTP calls to Google Generative Language REST API (v1beta)
with API keys passed strictly via the 'x-goog-api-key' header (never in URL query strings),
separate handling of HTTP 401/403 vs 429, real usageMetadata extraction, and NO silent
fallback to MockProvider in production.
"""

import json
import time
import uuid
import logging
import httpx
from typing import Any, Dict, List, Optional

from app.providers.base import BaseLLMProvider, ProviderError
from app.providers.mock_provider import MockProvider
from app.key_manager import KeyManager
from app.prompts import SYSTEM_PROMPT, get_qualification_prompt
from app.schemas import (
    LeadQualificationResult,
    LLMResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)

logger = logging.getLogger("LeadQualification.GeminiProvider")


def _sanitize_error_message(raw: str) -> str:
    """Ensure no API key pattern or sensitive token ever leaks into error logs."""
    if not raw:
        return "Unknown error"
    sanitized = raw
    for marker in ("key=", "AIza"):
        if marker in sanitized:
            sanitized = sanitized.split(marker)[0] + f"{marker}[REDACTED]"
    return sanitized[:300]


def _convert_tools_to_gemini(tools: List[ToolSpec]) -> List[Dict[str, Any]]:
    """Convert normalized ToolSpec objects into Gemini v1beta functionDeclarations."""
    if not tools:
        return []
    declarations = []
    for t in tools:
        declarations.append({
            "name": t.name,
            "description": t.description,
            "parameters": t.parameters_schema or {"type": "OBJECT", "properties": {}},
        })
    return [{"functionDeclarations": declarations}]


def _convert_messages_to_gemini(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert normalized conversation messages into Gemini v1beta contents."""
    contents: List[Dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        if role == "user":
            contents.append({
                "role": "user",
                "parts": [{"text": str(msg.get("content", ""))}],
            })
        elif role == "assistant":
            parts: List[Dict[str, Any]] = []
            if msg.get("content"):
                parts.append({"text": str(msg["content"])})
            for tc in msg.get("tool_calls", []):
                fc_part: Dict[str, Any] = {
                    "functionCall": {
                        "name": tc["name"],
                        "args": tc.get("arguments", {}),
                    }
                }
                thought_sig = tc.get("thought_signature")
                if isinstance(thought_sig, str) and thought_sig:
                    fc_part["thoughtSignature"] = thought_sig
                parts.append(fc_part)
            if parts:
                contents.append({"role": "model", "parts": parts})
        elif role == "tool":
            fr_part: Dict[str, Any] = {
                "functionResponse": {
                    "name": msg.get("tool_name", "unknown_tool"),
                    "response": msg.get("content", {}),
                }
            }
            if (
                contents
                and contents[-1].get("role") == "user"
                and contents[-1].get("parts")
                and all("functionResponse" in p for p in contents[-1]["parts"])
            ):
                contents[-1]["parts"].append(fr_part)
            else:
                contents.append({
                    "role": "user",
                    "parts": [fr_part],
                })
    return contents


def _extract_gemini_usage(data: Dict[str, Any]) -> TokenUsage:
    """Extract actual TokenUsage from Gemini usageMetadata without fabricating counts."""
    meta = data.get("usageMetadata")
    if not isinstance(meta, dict):
        return TokenUsage(usage_available=False)
    prompt_t = meta.get("promptTokenCount")
    cand_t = meta.get("candidatesTokenCount")
    total_t = meta.get("totalTokenCount")
    available = any(v is not None for v in (prompt_t, cand_t, total_t))
    return TokenUsage(
        prompt_tokens=prompt_t,
        completion_tokens=cand_t,
        total_tokens=total_t,
        usage_available=available,
    )


class GeminiProvider(BaseLLMProvider):
    """Google Gemini REST provider with key rotation, Tool Calling, and strict error handling."""

    def __init__(
        self,
        key_manager: KeyManager,
        model_name: str = "",
        allow_mock_fallback: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        super().__init__(provider_name=f"gemini ({model_name or 'unselected'})", is_mock=False)
        self.key_manager = key_manager
        self.model_name = model_name.strip()
        self.allow_mock_fallback = allow_mock_fallback
        self._http_client = http_client
        self.fallback_provider = MockProvider()

    async def _post_generate_content(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.model_name:
            raise ProviderError(
                provider="gemini",
                message="Gemini model name is not configured or approved.",
                retryable=False,
            )

        if not self.key_manager.has_keys:
            raise ProviderError(
                provider="gemini",
                message="No active Gemini API keys available.",
                retryable=False,
            )

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"
        max_attempts = max(1, self.key_manager.total_keys * 2)
        last_error: Optional[ProviderError] = None

        for attempt in range(max_attempts):
            api_key = self.key_manager.get_key()
            if not api_key:
                break

            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }

            try:
                if self._http_client is not None:
                    resp = await self._http_client.post(url, headers=headers, json=payload)
                else:
                    async with httpx.AsyncClient(timeout=35.0) as client:
                        resp = await client.post(url, headers=headers, json=payload)

                if resp.status_code in (401, 403):
                    self.key_manager.mark_auth_failed(api_key, resp.status_code)
                    last_error = ProviderError(
                        provider="gemini",
                        message=f"Authentication/permission failure (HTTP {resp.status_code}).",
                        status_code=resp.status_code,
                        retryable=False,
                    )
                    continue

                if resp.status_code == 429 or "RESOURCE_EXHAUSTED" in resp.text:
                    self.key_manager.mark_rate_limited(api_key, cooldown_seconds=60)
                    last_error = ProviderError(
                        provider="gemini",
                        message="Rate limit or quota exceeded (HTTP 429).",
                        status_code=429,
                        retryable=True,
                    )
                    continue

                if resp.status_code >= 400:
                    last_error = ProviderError(
                        provider="gemini",
                        message=f"Gemini API HTTP {resp.status_code}: {_sanitize_error_message(resp.text)}",
                        status_code=resp.status_code,
                        retryable=resp.status_code >= 500,
                    )
                    if resp.status_code < 500:
                        break
                    continue

                self.key_manager.mark_success(api_key)
                return resp.json()

            except httpx.HTTPError as e:
                logger.warning("Gemini network/HTTP error on attempt %d: %s", attempt + 1, type(e).__name__)
                last_error = ProviderError(
                    provider="gemini",
                    message=f"HTTP transport error ({type(e).__name__}).",
                    retryable=True,
                )
            except Exception as e:
                logger.error("Unexpected Gemini provider error: %s", _sanitize_error_message(str(e)))
                last_error = ProviderError(
                    provider="gemini",
                    message=f"Unexpected provider error ({type(e).__name__}).",
                    retryable=False,
                )
                break

        raise last_error or ProviderError(
            provider="gemini",
            message="All Gemini API attempts failed.",
            retryable=False,
        )

    async def list_available_models(self) -> List[Dict[str, Any]]:
        """
        Phase 1 Gate helper: query Gemini v1beta /models via x-goog-api-key header
        (never query string, never exposes keys) and return sanitized model metadata.
        """
        if not self.key_manager.has_keys:
            raise ProviderError(
                provider="gemini",
                message="No active Gemini API keys available for model discovery.",
                retryable=False,
            )
        api_key = self.key_manager.get_key()
        if not api_key:
            raise ProviderError(
                provider="gemini",
                message="No active Gemini API keys available for model discovery.",
                retryable=False,
            )
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        headers = {"x-goog-api-key": api_key}
        try:
            if self._http_client is not None:
                resp = await self._http_client.get(url, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                raise ProviderError(
                    provider="gemini",
                    message=f"Model discovery failed (HTTP {resp.status_code}): {_sanitize_error_message(resp.text)}",
                    status_code=resp.status_code,
                    retryable=resp.status_code >= 500,
                )
            data = resp.json()
            models: List[Dict[str, Any]] = []
            for m in data.get("models", []):
                raw_name = str(m.get("name", ""))
                short_name = raw_name.split("/")[-1] if "/" in raw_name else raw_name
                methods = list(m.get("supportedGenerationMethods", []))
                models.append({
                    "name": short_name,
                    "display_name": m.get("displayName", short_name),
                    "supported_generation_methods": methods,
                    "supports_generate_content": "generateContent" in methods,
                })
            return models
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                provider="gemini",
                message=f"Model discovery transport/parse error ({type(exc).__name__}).",
                retryable=True,
            ) from exc

    async def verify_model_capabilities(self, model_name: Optional[str] = None) -> Dict[str, Any]:
        """
        Phase 1 Gate helper: verify that the candidate Gemini model is listed,
        supports generateContent, and supports functionDeclarations (Tool Calling).
        """
        target = (model_name or self.model_name).strip()
        if not target:
            raise ProviderError(
                provider="gemini",
                message="No candidate Gemini model specified for verification.",
                retryable=False,
            )
        models = await self.list_available_models()
        match = next((m for m in models if m["name"] == target), None)
        if not match or not match["supports_generate_content"]:
            return {
                "model": target,
                "available": False,
                "supports_generate_content": False,
                "supports_tool_calling": False,
                "approved": False,
            }
        # Lightweight Tool Calling capability probe (uses self._http_client in tests)
        probe_payload = {
            "contents": [{"role": "user", "parts": [{"text": "Ping tool check"}]}],
            "tools": [{
                "functionDeclarations": [{
                    "name": "ping_check",
                    "description": "Capability probe",
                    "parameters": {"type": "OBJECT", "properties": {}},
                }]
            }],
            "generationConfig": {"maxOutputTokens": 16, "temperature": 0.0},
        }
        orig_model = self.model_name
        try:
            self.model_name = target
            probe_data = await self._post_generate_content(probe_payload)
            usage = _extract_gemini_usage(probe_data)
            return {
                "model": target,
                "available": True,
                "supports_generate_content": True,
                "supports_tool_calling": True,
                "usage_metadata_supported": usage.usage_available,
                "approved": False,  # Explicit user approval is still mandatory
            }
        finally:
            self.model_name = orig_model

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        payload: Dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": _convert_messages_to_gemini(messages),
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": max_output_tokens,
            },
        }
        gemini_tools = _convert_tools_to_gemini(tools)
        if gemini_tools:
            payload["tools"] = gemini_tools

        data = await self._post_generate_content(payload)
        usage = _extract_gemini_usage(data)

        candidates = data.get("candidates", [])
        if not candidates:
            raise ProviderError(provider="gemini", message="No candidates returned by Gemini API.")

        candidate = candidates[0]
        parts = candidate.get("content", {}).get("parts", [])
        text_chunks: List[str] = []
        tool_calls: List[ToolCall] = []

        for part in parts:
            if "text" in part and part["text"]:
                text_chunks.append(part["text"])
            if "functionCall" in part:
                fc = part["functionCall"]
                raw_sig = part.get("thoughtSignature")
                if raw_sig is None:
                    raw_sig = part.get("thought_signature")
                tool_calls.append(
                    ToolCall(
                        id=f"tc_{uuid.uuid4().hex[:8]}",
                        name=fc.get("name", ""),
                        arguments=fc.get("args") or {},
                        thought_signature=raw_sig if isinstance(raw_sig, str) and raw_sig else None,
                    )
                )

        return LLMResponse(
            content="\n".join(text_chunks).strip() if text_chunks else None,
            tool_calls=tool_calls,
            usage=usage,
            provider="gemini",
            model=self.model_name,
            is_mock=False,
            finish_reason=candidate.get("finishReason"),
        )

    async def qualify_lead(
        self,
        message: str,
        channel: str = "Website Contact Form",
    ) -> LeadQualificationResult:
        """Legacy single-shot qualification. Never silently falls back to Mock unless explicitly allowed."""
        start_time = time.perf_counter()
        user_prompt = get_qualification_prompt(message, channel)
        payload = {
            "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "response_mime_type": "application/json",
                "temperature": 0.2,
            },
        }

        try:
            data = await self._post_generate_content(payload)
            candidates = data.get("candidates", [])
            if not candidates:
                raise ProviderError(provider="gemini", message="No candidates returned by Gemini.")
            parts = candidates[0].get("content", {}).get("parts", [])
            if not parts:
                raise ProviderError(provider="gemini", message="No text parts in Gemini candidate.")

            raw_text = parts[0].get("text", "").strip()
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.startswith("```"):
                raw_text = raw_text[3:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]
            raw_text = raw_text.strip()

            parsed_json = json.loads(raw_text)
            result = LeadQualificationResult.model_validate(parsed_json)
            result.ai_provider = self.provider_name
            result.processing_time_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return result
        except Exception as exc:
            if self.allow_mock_fallback:
                logger.warning("Explicit local mock fallback enabled; falling back to MockProvider.")
                res = await self.fallback_provider.qualify_lead(message, channel)
                res.ai_provider = "mock-fallback (explicitly allowed in local dev)"
                return res
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(
                provider="gemini",
                message=f"Failed to parse or validate Gemini response ({type(exc).__name__}).",
            ) from exc
