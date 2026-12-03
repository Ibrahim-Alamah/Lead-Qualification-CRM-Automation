"""
Base abstract class and shared error types for LLM providers.
Enforces a uniform interface for Gemini, OpenAI, and Mock implementations,
supporting both legacy single-shot qualification and Agent Loop Tool Calling.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from app.schemas import LeadQualificationResult, LLMResponse, ToolSpec


class ProviderError(RuntimeError):
    """Controlled exception raised when an LLM provider fails or is unavailable."""

    def __init__(self, provider: str, message: str, status_code: Optional[int] = None, retryable: bool = False):
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.message = message
        self.status_code = status_code
        self.retryable = retryable


class BaseLLMProvider(ABC):
    """Abstract Base Class for Lead Qualification & Customer Service Agent AI Providers."""

    def __init__(self, provider_name: str, is_mock: bool = False):
        self.provider_name = provider_name
        self.is_mock = is_mock

    @abstractmethod
    async def qualify_lead(
        self,
        message: str,
        channel: str = "Website Contact Form"
    ) -> LeadQualificationResult:
        """Analyze a lead message in single-shot mode and return a LeadQualificationResult."""
        pass

    @abstractmethod
    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        """
        Execute a single agent turn with Tool Calling support and return a normalized LLMResponse
        including any tool_calls and actual TokenUsage when reported by the provider.
        """
        pass
