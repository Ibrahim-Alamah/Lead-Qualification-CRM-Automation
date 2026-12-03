"""
Phase 3 CostTracker & Atomic Budget Enforcement (Reserve -> Execute -> Settle) Tests.

Covers:
A. Conservative Reservation Estimation:
   - Long Arabic message (UTF-8 multi-byte conservative bound).
   - Messages containing tool_calls & tool results.
   - All 8 official tool JSON schemas.
   - Call approaching/exceeding max_input_tokens_per_call.
   - Unverified/retired model pricing fail-closed (PricingUnavailableError).
   - Insufficient budget rejection before dispatch.
   - Dynamic max_output_tokens clamping to remaining budget.
B. Actual Cost Exceeding Reservation & Settlement:
   - actual_usd == reserved_usd.
   - actual_usd > reserved_usd (exact overage_usd, formatted released_usd, honest cost kept).
   - Cumulative cap exceeded after settlement -> immediate BUDGET_LIMIT halt + next call blocked.
   - budget_overage_detected event recorded in AuditLog.
   - Concurrent reservations & concurrent settlements + no double reserve/settle.
   - Provider failure releasing active reservation + missing TokenUsage never fabricating $0.
C. Verified Pricing Integrity:
   - Reject unverified/retired models (gemini-2.5-pro, gemini-1.5-flash, unknown).
   - Exact input/output calculation for each verified model.
   - Reject cross-provider pricing mismatch (e.g. provider='gemini', model='gpt-4o-mini').
   - Mock runs strictly excluded from real avg cost/task.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any, Dict, List

import pytest

from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_registry import build_default_phase1_registry
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import (
    BudgetExceededError,
    CostTracker,
    DEFAULT_MODEL_PRICING,
    PricingUnavailableError,
    estimate_conservative_input_tokens,
)
from app.llm_router import LLMRouter
from app.prompts import AGENT_SYSTEM_PROMPT
from app.providers.base import BaseLLMProvider, ProviderError
from app.schemas import (
    LeadQualificationResult,
    LLMResponse,
    TerminationReason,
    TokenUsage,
    ToolCall,
    ToolSpec,
)
from app.storage.database import SQLiteDatabase


# ---------------------------------------------------------------------------
# A. Pricing Verification & Provider/Model Isolation
# ---------------------------------------------------------------------------

def test_verified_pricing_math_and_cross_provider_rejection(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_pricing.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    # Every entry in DEFAULT_MODEL_PRICING must carry verified_at & pricing_source
    for (prov, mod), p in DEFAULT_MODEL_PRICING.items():
        assert p.provider == prov
        assert p.model == mod
        assert p.pricing_source.startswith("https://")
        assert p.verified_at == "2026-12-03"

    # gemini-3.5-flash-lite: $0.30/1M in, $2.50/1M out
    # 10,000 in = $0.0030, 4,000 out = $0.0100 -> $0.01300000
    c_gem = tracker.calculate_cost_usd("gemini", "gemini-3.5-flash-lite", 10_000, 4_000)
    assert c_gem == Decimal("0.01300000")

    # gpt-4o-mini: $0.15/1M in, $0.60/1M out
    # 10,000 in = $0.0015, 4,000 out = $0.0024 -> $0.00390000
    c_oai = tracker.calculate_cost_usd("openai", "gpt-4o-mini", 10_000, 4_000)
    assert c_oai == Decimal("0.00390000")

    # Retired / unverified models MUST fail closed
    for bad_prov, bad_mod in [
        ("gemini", "gemini-2.5-pro"),
        ("gemini", "gemini-1.5-flash"),
        ("gemini", "gpt-4o-mini"),   # Wrong provider for gpt-4o-mini
        ("openai", "gemini-3.5-flash-lite"),  # Wrong provider for gemini model
        ("unknown", "model-x"),
    ]:
        with pytest.raises(PricingUnavailableError):
            tracker.calculate_cost_usd(bad_prov, bad_mod, 1000, 1000)


# ---------------------------------------------------------------------------
# B. Conservative Reservation Estimation & Dynamic max_output_tokens
# ---------------------------------------------------------------------------

def test_conservative_estimator_covers_arabic_tool_calls_and_all_8_tools(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_est.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"), max_input_tokens_per_call=20_000)
    tools = build_default_phase1_registry().list_specs()
    assert len(tools) == 8

    arabic_msg = "مرحباً، نحن شركة تقنية نبحث عن نظام ذكاء اصطناعي متكامل لتأهيل العملاء وربطه بنظام CRM. " * 25
    messages_plain = [{"role": "user", "content": arabic_msg}]
    messages_with_tools = [
        {"role": "user", "content": arabic_msg},
        {
            "role": "assistant",
            "content": "Calling tools",
            "tool_calls": [{"id": "tc1", "name": "score_lead_bant", "arguments": {"message": arabic_msg[:100]}}],
        },
        {"role": "tool", "tool_call_id": "tc1", "tool_name": "score_lead_bant", "content": {"lead_score": 85}},
    ]

    est_plain_no_tools = estimate_conservative_input_tokens(AGENT_SYSTEM_PROMPT, messages_plain, [])
    est_plain_with_8_tools = estimate_conservative_input_tokens(AGENT_SYSTEM_PROMPT, messages_plain, tools)
    est_with_tool_calls = estimate_conservative_input_tokens(AGENT_SYSTEM_PROMPT, messages_with_tools, tools)

    # Adding 8 tool schemas & tool_calls MUST increase conservative token bound
    assert est_plain_with_8_tools > est_plain_no_tools + 1000
    assert est_with_tool_calls > est_plain_with_8_tools
    # Arabic UTF-8 bytes >= 2x Arabic characters (much more conservative than chars // 3)
    assert est_plain_no_tools > len(arabic_msg)

    # Exceeding max_input_tokens_per_call MUST be rejected before dispatch
    huge_messages = [{"role": "user", "content": "أ" * 15_000}]
    with pytest.raises(BudgetExceededError, match="max_input_tokens_per_call"):
        tracker.compute_safe_call_budget(
            run_id="run_huge",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            system_prompt=AGENT_SYSTEM_PROMPT,
            messages=huge_messages,
            tools=tools,
        )


def test_dynamic_max_output_tokens_clamped_to_remaining_budget(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_clamp.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))
    tools = build_default_phase1_registry().list_specs()

    # Spend $0.0470 first so only $0.0030 remains
    r0 = tracker.reserve(
        run_id="run_clamp",
        provider="gemini",
        model="gemini-3.5-flash-lite",
        estimated_usd=Decimal("0.047"),
    )
    # 0 in + 18,800 out at $2.50/1M = $0.0470
    tracker.settle(r0, TokenUsage(prompt_tokens=0, completion_tokens=18_800, total_tokens=18_800, usage_available=True))

    # Remaining is $0.0030; requesting 1024 output tokens ($0.00256 alone + input cost > $0.0030)
    # MUST dynamically clamp max_output_tokens below 1024 so estimated_usd <= remaining ($0.0030)!
    _, effective_out, est_usd = tracker.compute_safe_call_budget(
        run_id="run_clamp",
        provider="gemini",
        model="gemini-3.5-flash-lite",
        system_prompt="Short system",
        messages=[{"role": "user", "content": "Short hi"}],
        tools=tools,
        requested_max_output_tokens=1024,
    )
    assert 1 <= effective_out < 1024
    assert est_usd <= Decimal("0.00300000")


# ---------------------------------------------------------------------------
# C. Settlement: actual == reserved, actual > reserved, overage, concurrency
# ---------------------------------------------------------------------------

def test_settle_exact_match_and_actual_exceeding_reserved(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_overage.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    # Case 1: actual_usd == reserved_usd ($0.0200 == $0.0200 -> 8,000 out tokens on gemini-3.5-flash-lite)
    r0 = tracker.reserve(run_id="run_ov", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.02"))
    s0 = tracker.settle(r0, TokenUsage(prompt_tokens=0, completion_tokens=8_000, total_tokens=8_000, usage_available=True))
    assert s0["actual_usd"] == Decimal("0.02000000")
    assert s0["released_usd"] == "0.00000000"
    assert s0["overage_usd"] == "0.00000000"
    assert s0["actual_exceeded_reservation"] is False
    assert s0["budget_cap_exceeded"] is False

    # Case 2: actual_usd ($0.0400) > reserved_usd ($0.0100) -> total $0.0600 > $0.0500 cap
    r1 = tracker.reserve(run_id="run_ov", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.01"))
    # 16,000 output tokens at $2.50/1M = $0.0400
    s1 = tracker.settle(r1, TokenUsage(prompt_tokens=0, completion_tokens=16_000, total_tokens=16_000, usage_available=True))
    assert s1["actual_usd"] == Decimal("0.04000000")
    assert s1["released_usd"] == "0.00000000"
    assert s1["overage_usd"] == "0.03000000"
    assert s1["over_cap_usd"] == "0.01000000"
    assert s1["committed_usd"] == "0.06000000"
    assert s1["actual_exceeded_reservation"] is True
    assert s1["budget_cap_exceeded"] is True

    # Next reservation MUST be rejected immediately
    with pytest.raises(BudgetExceededError):
        tracker.reserve(run_id="run_ov", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.0001"))


def test_missing_token_usage_never_fabricates_zero_cost(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_unknown.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    r1 = tracker.reserve(run_id="run_unk", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.03"))
    settled = tracker.settle(r1, TokenUsage(usage_available=False))
    assert settled["status"] == "usage_unknown"
    assert settled["actual_usd"] is None
    assert settled["cost_known"] is False

    with pytest.raises(BudgetExceededError):
        tracker.reserve(run_id="run_unk", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.03"))


def test_concurrent_reservations_and_concurrent_settlements_no_double_settle(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_concurrent.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    r_ids: List[str] = []

    def _try_reserve(_idx: int):
        try:
            return tracker.reserve(
                run_id="run_conc",
                provider="gemini",
                model="gemini-3.5-flash-lite",
                estimated_usd=Decimal("0.01"),
            )
        except BudgetExceededError:
            return None

    with ThreadPoolExecutor(max_workers=10) as pool:
        res_list = list(pool.map(_try_reserve, range(20)))

    r_ids = [r for r in res_list if r is not None]
    assert len(r_ids) == 5

    # Concurrent settlements for all 5 reservations (each 4,000 out tokens = $0.01)
    def _settle_one(rid: str):
        return tracker.settle(rid, TokenUsage(prompt_tokens=0, completion_tokens=4_000, total_tokens=4_000, usage_available=True))

    with ThreadPoolExecutor(max_workers=5) as pool:
        settled = list(pool.map(_settle_one, r_ids))
    assert len(settled) == 5

    summary = tracker.get_run_cost_summary("run_conc")
    assert summary["committed_usd"] == "0.05000000"
    assert summary["remaining_usd"] == "0.00000000"

    # Double settlement MUST be rejected
    with pytest.raises(ValueError, match="already finalized"):
        tracker.settle(r_ids[0], TokenUsage(prompt_tokens=0, completion_tokens=4_000, total_tokens=4_000, usage_available=True))


def test_mock_runs_strictly_excluded_from_real_average_cost(tmp_path):
    db = SQLiteDatabase(tmp_path / "cost_avg.db")
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    rm = tracker.reserve(run_id="run_mock", provider="mock", model="mock-rule-engine", estimated_usd=Decimal("0"), is_mock=True)
    tracker.settle(rm, TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150, usage_available=True))

    # Real run 1: 10,000 in ($0.003) + 0 out = $0.003
    r1 = tracker.reserve(run_id="run_real_1", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.01"))
    tracker.settle(r1, TokenUsage(prompt_tokens=10_000, completion_tokens=0, total_tokens=10_000, usage_available=True))

    # Real run 2: 10,000 in ($0.003) + 4,000 out ($0.010) = $0.013 -> avg = ($0.003 + $0.013)/2 = $0.008
    r2 = tracker.reserve(run_id="run_real_2", provider="gemini", model="gemini-3.5-flash-lite", estimated_usd=Decimal("0.02"))
    tracker.settle(r2, TokenUsage(prompt_tokens=10_000, completion_tokens=4_000, total_tokens=14_000, usage_available=True))

    avg = tracker.get_real_average_cost_per_task()
    assert avg["real_runs_count"] == 2
    assert avg["avg_cost_per_task_usd"] == "0.00800000"


# ---------------------------------------------------------------------------
# D. Orchestrator Integration: Overage Audit + Immediate Halt + Fail-Closed Pricing
# ---------------------------------------------------------------------------

class _SimulatedLiveProvider(BaseLLMProvider):
    """Simulates a live Gemini provider (no network calls) to test Orchestrator budget behavior."""

    def __init__(self, model_name: str, completion_tokens: int = 100, fail: bool = False):
        super().__init__(provider_name=f"gemini ({model_name})", is_mock=False)
        self.model_name = model_name
        self.completion_tokens = completion_tokens
        self.fail = fail
        self.calls_received = 0
        self.last_max_output_tokens = None

    async def qualify_lead(self, message: str, channel: str = "Website Contact Form") -> LeadQualificationResult:
        raise NotImplementedError

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        self.calls_received += 1
        self.last_max_output_tokens = max_output_tokens
        if self.fail:
            raise ProviderError(provider="gemini", message="Simulated 503 outage")
        return LLMResponse(
            content="Calling tool",
            tool_calls=[ToolCall(id="tc_sim", name="search_memory_leads", arguments={"query": "x"})],
            usage=TokenUsage(
                prompt_tokens=500,
                completion_tokens=self.completion_tokens,
                total_tokens=500 + self.completion_tokens,
                usage_available=True,
            ),
            provider="gemini",
            model=self.model_name,
            is_mock=False,
        )


def test_orchestrator_halts_immediately_on_overage_audits_and_fails_closed_on_unverified_pricing(tmp_path):
    db = SQLiteDatabase(tmp_path / "orch_ov.db")
    audit = AuditLogRepository(db)
    tracker = CostTracker(db, budget_cap_usd=Decimal("0.05"))

    # 1. Unverified/retired model MUST fail closed BEFORE calling the provider
    unverified_prov = _SimulatedLiveProvider(model_name="gemini-2.5-pro")
    router_unv = LLMRouter(primary_provider=unverified_prov, use_mock=False, is_production=False, gemini_model_approved=True)
    orch_unv = AgentOrchestrator(llm_router=router_unv, audit_log=audit, cost_tracker=tracker)
    res_unv = asyncio.run(orch_unv.run(message="Test unverified pricing", run_id="run_unv"))
    assert res_unv.status == "stopped"
    assert res_unv.termination_reason == TerminationReason.BUDGET_LIMIT
    assert unverified_prov.calls_received == 0
    assert any(e["event_type"] == "pricing_unavailable" for e in audit.get_events_for_run("run_unv"))

    # 2. Overage during settlement (25,000 out tokens = $0.0625 > $0.05 cap) ->
    #    MUST log budget_overage_detected AND halt immediately after Turn 1 (calls_received == 1)!
    ov_prov = _SimulatedLiveProvider(model_name="gemini-3.5-flash-lite", completion_tokens=25_000)
    router_ov = LLMRouter(primary_provider=ov_prov, use_mock=False, is_production=False, gemini_model_approved=True)
    orch_ov = AgentOrchestrator(llm_router=router_ov, audit_log=audit, cost_tracker=tracker, max_tokens_per_task=500_000)
    res_ov = asyncio.run(orch_ov.run(message="Test overage halt", run_id="run_ov_halt"))
    assert res_ov.status == "stopped"
    assert res_ov.termination_reason == TerminationReason.BUDGET_LIMIT
    assert ov_prov.calls_received == 1  # Halted immediately; no 2nd LLM call!
    assert ov_prov.last_max_output_tokens <= 1024

    ov_events = [e["event_type"] for e in audit.get_events_for_run("run_ov_halt")]
    assert "budget_overage_detected" in ov_events
    assert "budget_limit_exceeded" in ov_events

    # 3. Provider failure releases reservation cleanly (committed remains $0.00000000)
    fail_prov = _SimulatedLiveProvider(model_name="gemini-3.5-flash-lite", fail=True)
    router_fail = LLMRouter(primary_provider=fail_prov, use_mock=False, is_production=False, gemini_model_approved=True)
    orch_fail = AgentOrchestrator(llm_router=router_fail, audit_log=audit, cost_tracker=tracker)
    res_fail = asyncio.run(orch_fail.run(message="Test failure release", run_id="run_fail_rel"))
    assert res_fail.status == "failed"
    assert res_fail.termination_reason == TerminationReason.PROVIDER_ERROR
    assert tracker.get_run_cost_summary("run_fail_rel")["committed_usd"] == "0.00000000"
