"""
LLM Router enforcing approved Gemini / OpenAI / Mock provider policy:
- Production: Gemini is the sole active primary provider (requires explicit model approval).
- OpenAI: Design-only fallback (disabled by default via ENABLE_OPENAI_FALLBACK=False;
  NOT active in production until live connection is verified & approved; HTTP Mock is test-only).
- MockProvider: Strictly for explicit local/unit testing (is_mock=True);
  NEVER silently fallen back to in production under any circumstance.
- Controlled Failure: If Gemini fails and no other verified live provider is enabled,
  raises a clear, controlled ProviderError.
"""

import logging
from typing import Any, Dict, List, Optional

from app.config import settings
from app.key_manager import KeyManager
from app.providers.base import BaseLLMProvider, ProviderError
from app.providers.gemini_provider import GeminiProvider
from app.providers.openai_provider import OpenAIProvider
from app.providers.mock_provider import MockProvider
from app.schemas import LLMResponse, ToolSpec

logger = logging.getLogger("LeadQualification.LLMRouter")


class LLMRouter:
    """Routes agent LLM calls according to strict production/test safety policies."""

    def __init__(
        self,
        primary_provider: Optional[BaseLLMProvider] = None,
        fallback_provider: Optional[BaseLLMProvider] = None,
        mock_provider: Optional[MockProvider] = None,
        enable_openai_fallback: Optional[bool] = None,
        is_production: Optional[bool] = None,
        use_mock: bool = False,
        gemini_model_approved: Optional[bool] = None,
        approved_gemini_model: Optional[str] = None,
    ):
        self.is_production = settings.is_production if is_production is None else is_production
        self.enable_openai_fallback = (
            settings.ENABLE_OPENAI_FALLBACK if enable_openai_fallback is None else enable_openai_fallback
        )
        self.gemini_model_approved = (
            settings.GEMINI_MODEL_APPROVED if gemini_model_approved is None else gemini_model_approved
        )
        self.approved_gemini_model = approved_gemini_model.strip() if approved_gemini_model else None
        self.use_mock = use_mock

        if self.is_production and self.use_mock:
            raise ProviderError(
                provider="router",
                message="MockProvider cannot be enabled in production environment.",
                retryable=False,
            )

        self.mock_provider = mock_provider or MockProvider()

        if primary_provider is not None:
            self.primary_provider = primary_provider
        else:
            km = KeyManager(settings.gemini_api_keys)
            self.primary_provider = GeminiProvider(
                key_manager=km,
                model_name=settings.GEMINI_MODEL,
                allow_mock_fallback=False,
            )

        if fallback_provider is not None:
            self.fallback_provider: Optional[BaseLLMProvider] = fallback_provider
        elif self.enable_openai_fallback:
            self.fallback_provider = OpenAIProvider(
                api_key=settings.OPENAI_API_KEY,
                model_name=settings.OPENAI_MODEL,
                allow_mock_fallback=False,
            )
        else:
            self.fallback_provider = None

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        """
        Execute a tool-calling turn via the active provider.
        Never silently falls back to MockProvider when primary fails.
        """
        if self.use_mock:
            if self.is_production:
                raise ProviderError(
                    provider="router",
                    message="MockProvider is forbidden in production.",
                )
            return await self.mock_provider.chat_with_tools(
                messages=messages,
                tools=tools,
                system_prompt=system_prompt,
                max_output_tokens=max_output_tokens,
            )

        # Gate Gemini live execution on explicit model approval (Phase 1 Gate)
        if isinstance(self.primary_provider, GeminiProvider):
            if not self.gemini_model_approved:
                raise ProviderError(
                    provider="gemini",
                    message=(
                        "Gemini model has not received explicit user approval yet "
                        "(set GEMINI_MODEL_APPROVED=True after approving the verified model)."
                    ),
                    retryable=False,
                )
            if self.approved_gemini_model and self.primary_provider.model_name != self.approved_gemini_model:
                raise ProviderError(
                    provider="gemini",
                    message=(
                        f"Gemini model '{self.primary_provider.model_name}' does not match "
                        f"explicitly approved model '{self.approved_gemini_model}'."
                    ),
                    retryable=False,
                )

        try:
            return await self.primary_provider.chat_with_tools(
                messages=messages,
                tools=tools,
                system_prompt=system_prompt,
                max_output_tokens=max_output_tokens,
            )
        except ProviderError as primary_err:
            logger.error("Primary provider failed: %s", primary_err.message)

            if self.enable_openai_fallback and self.fallback_provider is not None:
                logger.warning("Attempting configured fallback provider (%s).", self.fallback_provider.provider_name)
                try:
                    return await self.fallback_provider.chat_with_tools(
                        messages=messages,
                        tools=tools,
                        system_prompt=system_prompt,
                        max_output_tokens=max_output_tokens,
                    )
                except ProviderError as fb_err:
                    raise ProviderError(
                        provider="router",
                        message=(
                            f"Primary provider failed ({primary_err.message}) and "
                            f"fallback provider failed ({fb_err.message}). "
                            "No silent fallback to Mock is permitted."
                        ),
                        retryable=False,
                    ) from fb_err

            raise ProviderError(
                provider="router",
                message=(
                    f"Primary provider ({self.primary_provider.provider_name}) failed: {primary_err.message}. "
                    "No verified live fallback provider is enabled; silent fallback to Mock is prohibited."
                ),
                status_code=primary_err.status_code,
                retryable=False,
            ) from primary_err
