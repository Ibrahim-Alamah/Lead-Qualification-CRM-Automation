"""
Central Lead Qualification Engine orchestrator.
Preserves legacy single-shot interface while respecting Phase 1 safety settings
(no silent fallback to MockProvider in production).
"""

import logging
from typing import Dict, Any
from app.config import settings
from app.key_manager import KeyManager
from app.schemas import LeadQualificationResult, LeadInquiryRequest
from app.providers import BaseLLMProvider, GeminiProvider, OpenAIProvider, MockProvider

logger = logging.getLogger("LeadQualification.Engine")


class LeadQualificationEngine:
    """Main orchestration engine for legacy single-shot lead qualification."""

    def __init__(self):
        self.provider: BaseLLMProvider = self._initialize_provider()

    def _initialize_provider(self) -> BaseLLMProvider:
        provider_type = settings.LLM_PROVIDER.lower()
        logger.info("Initializing Lead Qualification Provider: [%s]", provider_type)

        allow_mock_fallback = settings.ALLOW_MOCK_FALLBACK and not settings.is_production

        if provider_type == "gemini":
            key_mgr = KeyManager(settings.gemini_api_keys)
            return GeminiProvider(
                key_manager=key_mgr,
                model_name=settings.GEMINI_MODEL,
                allow_mock_fallback=allow_mock_fallback,
            )
        elif provider_type == "openai":
            return OpenAIProvider(
                api_key=settings.OPENAI_API_KEY,
                model_name=settings.OPENAI_MODEL,
                allow_mock_fallback=allow_mock_fallback,
            )
        elif provider_type == "mock":
            return MockProvider()
        else:
            logger.warning("Unrecognized provider '%s'. Defaulting to Gemini.", provider_type)
            key_mgr = KeyManager(settings.gemini_api_keys)
            return GeminiProvider(
                key_manager=key_mgr,
                model_name=settings.GEMINI_MODEL,
                allow_mock_fallback=allow_mock_fallback,
            )

    async def qualify(self, request: LeadInquiryRequest) -> LeadQualificationResult:
        """Executes single-shot qualification on the provided lead inquiry."""
        return await self.provider.qualify_lead(
            message=request.message,
            channel=request.channel or "Website Contact Form",
        )

    def get_status(self) -> Dict[str, Any]:
        """Returns engine diagnostic information (masked keys only)."""
        status: Dict[str, Any] = {
            "app_env": settings.APP_ENV,
            "configured_provider": settings.LLM_PROVIDER,
            "active_provider_name": self.provider.provider_name,
            "has_gemini_keys": settings.has_gemini_keys,
            "total_gemini_keys": len(settings.gemini_api_keys),
            "has_openai_key": settings.has_openai_key,
            "allow_mock_fallback": settings.ALLOW_MOCK_FALLBACK,
            "enable_openai_fallback": settings.ENABLE_OPENAI_FALLBACK,
        }
        if isinstance(self.provider, GeminiProvider):
            status["key_stats"] = self.provider.key_manager.get_stats()
        return status


# Singleton instance
engine = LeadQualificationEngine()
