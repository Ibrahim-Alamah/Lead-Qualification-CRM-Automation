"""
Phase 1 Preliminary Budget & Usage Guard.

Enforces hard limits on LLM call count and cumulative token consumption per task
from day one. Explicitly does NOT claim to guarantee an exact financial USD cap
until Phase 3's CostTracker is wired with documented model pricing and real Token Usage.
"""

from typing import Optional
from app.config import settings
from app.schemas import TokenUsage


class UsageLimitExceededError(RuntimeError):
    """Raised before an LLM call when configured call or token limits would be exceeded."""


class PreliminaryBudgetGuard:
    """
    Phase 1 preliminary usage guard enforcing max LLM calls and max tokens per task.
    """

    def __init__(
        self,
        max_llm_calls: Optional[int] = None,
        max_tokens_per_task: Optional[int] = None,
        target_budget_cap_usd: Optional[float] = None,
    ):
        self.max_llm_calls = max_llm_calls if max_llm_calls is not None else settings.AGENT_MAX_LLM_CALLS
        self.max_tokens_per_task = (
            max_tokens_per_task if max_tokens_per_task is not None else settings.AGENT_MAX_TOKENS_PER_TASK
        )
        self.target_budget_cap_usd = (
            target_budget_cap_usd if target_budget_cap_usd is not None else settings.AGENT_BUDGET_CAP_USD
        )
        # Explicit flag: Phase 1 enforces call/token limits only, NOT an exact USD guarantee.
        self.financial_cap_enforced: bool = False

        self.llm_calls_made: int = 0
        self.total_tokens_used: int = 0

    def check_before_call(self, estimated_next_tokens: int = 0) -> None:
        """Reject the next LLM call before dispatching if call or token limits are reached."""
        if self.llm_calls_made >= self.max_llm_calls:
            raise UsageLimitExceededError(
                f"Maximum LLM calls per task reached ({self.llm_calls_made}/{self.max_llm_calls})."
            )
        if self.total_tokens_used + max(0, estimated_next_tokens) > self.max_tokens_per_task:
            raise UsageLimitExceededError(
                f"Maximum token limit per task would be exceeded "
                f"({self.total_tokens_used + max(0, estimated_next_tokens)}/{self.max_tokens_per_task})."
            )

    def record_usage(self, usage: TokenUsage) -> None:
        """Record completed LLM call and reported token usage without fabricating missing counts."""
        self.llm_calls_made += 1
        if usage.usage_available:
            if usage.total_tokens is not None:
                self.total_tokens_used += max(0, usage.total_tokens)
            else:
                self.total_tokens_used += max(0, (usage.prompt_tokens or 0) + (usage.completion_tokens or 0))
