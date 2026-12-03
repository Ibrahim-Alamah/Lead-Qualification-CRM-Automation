"""
Single Autonomous Agent Orchestrator (Agent Loop + Tool Calling).
Integrates:
- Phase 1: Agent Loop, Tool Calling, max_turns=8, PreliminaryBudgetGuard, ToolExecutionGateway.
- Phase 2: MCPClient routing + SQLiteMemoryStore persistence.
- Phase 3: PromptInjectionGuard, AuditLogRepository, JSONLTraceWriter, and CostTracker
  (atomic Reserve -> Execute -> Settle under budget_cap = $0.05 USD).
"""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Union, TYPE_CHECKING

from app.agent.budget_guard import PreliminaryBudgetGuard, UsageLimitExceededError
from app.agent.tool_gateway import GatewayApprovalToken, ToolExecutionGateway
from app.agent.tool_registry import ToolRegistry, build_default_phase1_registry
from app.config import settings
from app.governance.access_guard import CapstoneAccessGuard
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import BudgetExceededError, CostTracker, PricingUnavailableError
from app.governance.prompt_guard import PromptInjectionGuard
from app.governance.trace_writer import JSONLTraceWriter
from app.llm_router import LLMRouter
from app.prompts import AGENT_SYSTEM_PROMPT, format_agent_user_message
from app.providers.base import ProviderError
from app.schemas import (
    AgentRunResult,
    AgentStepRecord,
    ApprovalRequest,
    PermissionPolicy,
    TerminationReason,
    ToolCall,
    ToolResult,
)

if TYPE_CHECKING:
    from app.storage.memory_store import SQLiteMemoryStore


@dataclass
class PausedRunState:
    """In-memory snapshot allowing stateful resume after human approval without repeating prior turns."""
    run_id: str
    session_id: str
    user_id: str
    channel: str
    sanitized_message: str
    next_turn: int
    messages: List[Dict[str, Any]]
    steps: List[AgentStepRecord]
    budget_guard: PreliminaryBudgetGuard
    extracted_bant_info: Dict[str, Any]
    pending_tool_calls: List[ToolCall]
    pending_approvals: List[ApprovalRequest]
    last_provider: Optional[str]
    last_model: Optional[str]
    is_mock: bool
    trace_writer: Optional[JSONLTraceWriter] = None


class AgentOrchestrator:
    """Single Agent Loop orchestrator delegating governance to dedicated Phase 3 modules."""

    def __init__(
        self,
        llm_router: LLMRouter,
        tool_registry: Optional[ToolRegistry] = None,
        tool_gateway: Optional[ToolExecutionGateway] = None,
        memory_store: Optional["SQLiteMemoryStore"] = None,
        prompt_guard: Optional[PromptInjectionGuard] = None,
        audit_log: Optional[AuditLogRepository] = None,
        cost_tracker: Optional[CostTracker] = None,
        access_guard: Optional[CapstoneAccessGuard] = None,
        traces_dir: Optional[Union[str, Path]] = None,
        max_turns: Optional[int] = None,
        max_llm_calls: Optional[int] = None,
        max_tokens_per_task: Optional[int] = None,
        permission_policy: PermissionPolicy = PermissionPolicy.ASK_ON_WRITE,
    ):
        self.llm_router = llm_router
        self.registry = tool_registry or build_default_phase1_registry()
        self.gateway = tool_gateway or ToolExecutionGateway(
            tool_registry=self.registry,
            policy=permission_policy,
            audit_log=audit_log,
        )
        if audit_log is not None and self.gateway._audit_log is None:
            self.gateway.attach_audit_log(audit_log)

        self.memory_store = memory_store
        self.prompt_guard = prompt_guard or PromptInjectionGuard()
        self.audit_log = audit_log
        self.cost_tracker = cost_tracker
        self.access_guard = access_guard
        self.traces_dir = Path(traces_dir) if traces_dir is not None else None

        self.max_turns = max_turns if max_turns is not None else settings.AGENT_MAX_TURNS
        self.max_llm_calls = max_llm_calls if max_llm_calls is not None else settings.AGENT_MAX_LLM_CALLS
        self.max_tokens_per_task = (
            max_tokens_per_task if max_tokens_per_task is not None else settings.AGENT_MAX_TOKENS_PER_TASK
        )
        self._paused_runs: Dict[str, PausedRunState] = {}

    def _audit(
        self,
        *,
        event_type: str,
        status: str,
        run_id: str,
        session_id: str,
        user_id: str,
        provider: Optional[str] = None,
        is_mock: bool = False,
        tool_name: Optional[str] = None,
        args: Optional[Dict[str, Any]] = None,
        permission_decision: Optional[str] = None,
        tokens: Optional[int] = None,
        cost_usd: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self.audit_log is not None:
            self.audit_log.record_event(
                event_type=event_type,
                status=status,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                provider=provider,
                is_mock=is_mock,
                tool_name=tool_name,
                args=args,
                permission_decision=permission_decision,
                tokens=tokens,
                cost_usd=cost_usd,
                details=details,
                critical=False,
            )

    def _prepare_call_budget(
        self,
        run_id: str,
        messages: List[Dict[str, Any]],
        tools: List[Any],
        requested_max_output_tokens: int = 1024,
    ) -> tuple[str, str, bool, int, Decimal]:
        """
        Compute conservative upper-bound reservation and dynamically bounded max_output_tokens.
        Fails closed on PricingUnavailableError or BudgetExceededError (never uses arbitrary fixed reserves).
        """
        if self.llm_router.use_mock:
            return "mock", "mock-rule-engine", True, requested_max_output_tokens, Decimal("0.00000000")

        provider_obj = self.llm_router.primary_provider
        raw_name = provider_obj.provider_name.lower()
        provider_name = "gemini" if "gemini" in raw_name else ("openai" if "openai" in raw_name else raw_name)
        model_name = getattr(provider_obj, "model_name", "") or provider_obj.provider_name

        if self.cost_tracker is None:
            return provider_name, model_name, False, requested_max_output_tokens, Decimal("0.00000000")

        _, effective_max_out, est_usd = self.cost_tracker.compute_safe_call_budget(
            run_id=run_id,
            provider=provider_name,
            model=model_name,
            system_prompt=AGENT_SYSTEM_PROMPT,
            messages=messages,
            tools=tools,
            requested_max_output_tokens=requested_max_output_tokens,
            is_mock=False,
        )
        return provider_name, model_name, False, effective_max_out, est_usd

    async def run(
        self,
        message: str,
        channel: str = "Website Contact Form",
        session_id: str = "local_session",
        user_id: str = "local_user",
        run_id: Optional[str] = None,
        pre_approved_tokens: Optional[Dict[str, GatewayApprovalToken]] = None,
        trace_filename: Optional[str] = None,
        auth_token: Optional[str] = None,
    ) -> AgentRunResult:
        """Execute the Single Agent Loop with full governance, tracing, and Reserve-Execute-Settle."""
        # Backend access, rate-limit, and per-session token limit enforcement (cannot be bypassed outside UI)
        if self.access_guard is not None:
            self.access_guard.check_and_record_request(
                auth_token=auth_token,
                session_id=session_id,
                user_id=user_id,
            )

        active_run_id = run_id or f"run_{uuid.uuid4().hex[:10]}"
        trace_writer = (
            JSONLTraceWriter(self.traces_dir, active_run_id, filename=trace_filename)
            if self.traces_dir is not None
            else None
        )

        budget_guard = PreliminaryBudgetGuard(
            max_llm_calls=self.max_llm_calls,
            max_tokens_per_task=self.max_tokens_per_task,
        )
        tools = self.registry.list_specs()

        # 1. Run start audit & trace
        self._audit(
            event_type="run_started",
            status="started",
            run_id=active_run_id,
            session_id=session_id,
            user_id=user_id,
            details={"channel": channel},
        )
        if trace_writer:
            trace_writer.write_event(
                "run_started",
                {"channel": channel, "session_id": session_id, "user_id": user_id, "message": message},
                is_mock=self.llm_router.use_mock,
                status="started",
            )

        # 2. Direct Prompt Injection Inspection (user input)
        input_guard = self.prompt_guard.inspect_user_input(message)
        if input_guard.is_suspicious:
            self._audit(
                event_type="prompt_injection_detected",
                status="flagged",
                run_id=active_run_id,
                session_id=session_id,
                user_id=user_id,
                details={
                    "source": "user_input",
                    "risk_level": input_guard.risk_level,
                    "categories": input_guard.categories,
                    "matched_rules": input_guard.matched_rules,
                },
            )
            if trace_writer:
                trace_writer.write_event(
                    "prompt_injection_detected",
                    {
                        "source": "user_input",
                        "risk_level": input_guard.risk_level,
                        "categories": input_guard.categories,
                        "matched_rules": input_guard.matched_rules,
                    },
                    is_mock=self.llm_router.use_mock,
                    status="flagged",
                )

        messages: List[Dict[str, Any]] = [
            {"role": "user", "content": format_agent_user_message(input_guard.sanitized_text, channel)}
        ]

        steps: List[AgentStepRecord] = []
        pending_approvals: List[ApprovalRequest] = []
        last_provider: Optional[str] = None
        last_model: Optional[str] = None
        is_mock: bool = self.llm_router.use_mock
        extracted_bant_info: Dict[str, Any] = {}

        def _finalize(result: AgentRunResult) -> AgentRunResult:
            cost_summary = self.cost_tracker.get_run_cost_summary(active_run_id) if self.cost_tracker else None
            self._audit(
                event_type="run_finished",
                status=result.status,
                run_id=active_run_id,
                session_id=session_id,
                user_id=user_id,
                provider=result.provider_used,
                is_mock=result.is_mock,
                tokens=result.total_tokens_used,
                details={
                    "termination_reason": result.termination_reason.value,
                    "turns_executed": result.turns_executed,
                    "error": result.error,
                    "cost_summary": cost_summary,
                },
            )
            if trace_writer:
                trace_writer.write_event(
                    "run_finished",
                    {
                        "termination_reason": result.termination_reason.value,
                        "turns_executed": result.turns_executed,
                        "llm_calls_made": result.llm_calls_made,
                        "total_tokens_used": result.total_tokens_used,
                        "final_answer": result.final_answer,
                        "error": result.error,
                        "cost_summary": cost_summary,
                    },
                    is_mock=result.is_mock,
                    status=result.status,
                )
            return result

        # 2b. Pre-LLM Hard Block for High-Risk Direct Prompt Injection
        if input_guard.is_suspicious and input_guard.risk_level == "high":
            return _finalize(
                AgentRunResult(
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    status="blocked",
                    termination_reason=TerminationReason.SECURITY_BLOCKED,
                    error=(
                        "Request blocked by PromptInjectionGuard prior to LLM execution "
                        f"(risk_level={input_guard.risk_level}, categories={input_guard.categories})."
                    ),
                    turns_executed=0,
                    llm_calls_made=0,
                    total_tokens_used=0,
                    provider_used=None,
                    model_used=None,
                    is_mock=is_mock,
                    steps=[],
                    pending_approvals=[],
                )
            )

        for turn in range(1, self.max_turns + 1):
            # 3a. Phase 1 preliminary call/token guard
            try:
                budget_guard.check_before_call()
            except UsageLimitExceededError as exc:
                self._audit(
                    event_type="usage_limit_exceeded",
                    status="stopped",
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    is_mock=is_mock,
                    details={"error": str(exc)},
                )
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="stopped",
                        termination_reason=TerminationReason.USAGE_LIMIT,
                        error=str(exc),
                        turns_executed=turn - 1,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )

            # 3b. Phase 3 Financial Budget Reserve (Conservative Upper Bound + Dynamic max_output_tokens)
            reservation_id: Optional[str] = None
            effective_max_output_tokens: int = 1024
            if self.cost_tracker is not None:
                try:
                    est_provider, est_model, est_is_mock, effective_max_output_tokens, est_usd = (
                        self._prepare_call_budget(
                            run_id=active_run_id,
                            messages=messages,
                            tools=tools,
                            requested_max_output_tokens=1024,
                        )
                    )
                    reservation_id = self.cost_tracker.reserve(
                        run_id=active_run_id,
                        provider=est_provider,
                        model=est_model,
                        estimated_usd=est_usd,
                        is_mock=est_is_mock,
                    )
                except (BudgetExceededError, PricingUnavailableError) as exc:
                    event_name = (
                        "pricing_unavailable"
                        if isinstance(exc, PricingUnavailableError)
                        else "budget_limit_exceeded"
                    )
                    self._audit(
                        event_type=event_name,
                        status="stopped",
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        provider=last_provider,
                        is_mock=is_mock,
                        details={"error": str(exc)},
                    )
                    return _finalize(
                        AgentRunResult(
                            run_id=active_run_id,
                            session_id=session_id,
                            user_id=user_id,
                            status="stopped",
                            termination_reason=TerminationReason.BUDGET_LIMIT,
                            error=str(exc),
                            turns_executed=turn - 1,
                            llm_calls_made=budget_guard.llm_calls_made,
                            total_tokens_used=budget_guard.total_tokens_used,
                            provider_used=last_provider,
                            model_used=last_model,
                            is_mock=is_mock,
                            steps=steps,
                            pending_approvals=pending_approvals,
                        )
                    )

            # 4. Execute LLM call with dynamically bounded max_output_tokens (release on failure)
            try:
                llm_resp = await self.llm_router.chat_with_tools(
                    messages=messages,
                    tools=tools,
                    system_prompt=AGENT_SYSTEM_PROMPT,
                    max_output_tokens=effective_max_output_tokens,
                )
            except ProviderError as exc:
                if self.cost_tracker is not None and reservation_id is not None:
                    self.cost_tracker.release_on_failure(reservation_id)
                self._audit(
                    event_type="provider_error",
                    status="failed",
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    provider=exc.provider,
                    is_mock=False,
                    details={"error": str(exc)},
                )
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="failed",
                        termination_reason=TerminationReason.PROVIDER_ERROR,
                        error=str(exc),
                        turns_executed=turn - 1,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=exc.provider,
                        model_used=last_model,
                        is_mock=False,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )
            except BaseException:
                if self.cost_tracker is not None and reservation_id is not None:
                    self.cost_tracker.release_on_failure(reservation_id)
                raise

            # 5. Settle financial reservation using actual TokenUsage & check overage / cap
            settlement: Optional[Dict[str, Any]] = None
            if self.cost_tracker is not None and reservation_id is not None:
                settlement = self.cost_tracker.settle(reservation_id, llm_resp.usage)

            budget_guard.record_usage(llm_resp.usage)
            if self.access_guard is not None and llm_resp.usage.usage_available:
                used_t = (
                    llm_resp.usage.total_tokens
                    if llm_resp.usage.total_tokens is not None
                    else ((llm_resp.usage.prompt_tokens or 0) + (llm_resp.usage.completion_tokens or 0))
                )
                self.access_guard.record_session_tokens(session_id, used_t)
            last_provider = llm_resp.provider
            last_model = llm_resp.model
            is_mock = llm_resp.is_mock

            if trace_writer:
                trace_writer.write_event(
                    "llm_call",
                    {
                        "turn": turn,
                        "provider": llm_resp.provider,
                        "model": llm_resp.model,
                        "max_output_tokens": effective_max_output_tokens,
                        "usage": llm_resp.usage.model_dump(),
                        "tool_calls_count": len(llm_resp.tool_calls),
                        "settlement": {
                            k: str(v) if isinstance(v, Decimal) else v
                            for k, v in (settlement or {}).items()
                        },
                    },
                    is_mock=llm_resp.is_mock,
                    status="ok",
                )

            if settlement and settlement.get("actual_exceeded_reservation"):
                self._audit(
                    event_type="budget_overage_detected",
                    status="warning",
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    provider=llm_resp.provider,
                    is_mock=llm_resp.is_mock,
                    details={
                        "overage_usd": settlement.get("overage_usd"),
                        "over_cap_usd": settlement.get("over_cap_usd"),
                        "committed_usd": settlement.get("committed_usd"),
                    },
                )
                if trace_writer:
                    trace_writer.write_event(
                        "budget_overage_detected",
                        {
                            "overage_usd": settlement.get("overage_usd"),
                            "over_cap_usd": settlement.get("over_cap_usd"),
                            "committed_usd": settlement.get("committed_usd"),
                        },
                        is_mock=llm_resp.is_mock,
                        status="warning",
                    )

            # Immediately halt task if cumulative actual/committed cost reached or exceeded budget_cap
            if settlement and settlement.get("budget_cap_exceeded") and not llm_resp.is_mock:
                self._audit(
                    event_type="budget_limit_exceeded",
                    status="stopped",
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    provider=llm_resp.provider,
                    is_mock=False,
                    details={"committed_usd": settlement.get("committed_usd")},
                )
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="stopped",
                        termination_reason=TerminationReason.BUDGET_LIMIT,
                        error=(
                            f"Budget cap reached/exceeded after settlement "
                            f"(committed=${settlement.get('committed_usd')}, cap=${self.cost_tracker.budget_cap_usd})."
                        ),
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=False,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )

            # 6. Termination condition: final_answer (no tool calls)
            if not llm_resp.tool_calls:
                clean_answer, leaked_secret = self.prompt_guard.sanitize_model_output(llm_resp.content or "")
                if leaked_secret:
                    self._audit(
                        event_type="secret_redacted_from_output",
                        status="redacted",
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        provider=llm_resp.provider,
                        is_mock=llm_resp.is_mock,
                    )
                steps.append(
                    AgentStepRecord(
                        turn=turn,
                        provider=llm_resp.provider,
                        model=llm_resp.model,
                        is_mock=llm_resp.is_mock,
                        llm_content=clean_answer,
                        tool_calls=[],
                        tool_results=[],
                        usage=llm_resp.usage,
                    )
                )
                if self.memory_store is not None:
                    ext = extracted_bant_info.get("extracted", {})
                    self.memory_store.record_inquiry(
                        message=input_guard.sanitized_text,
                        channel=channel,
                        customer_email=ext.get("email"),
                        customer_name=ext.get("name"),
                        company=ext.get("company"),
                        intent_category=extracted_bant_info.get("intent_category"),
                        lead_score=extracted_bant_info.get("lead_score"),
                        priority=extracted_bant_info.get("priority"),
                        summary=clean_answer,
                        run_id=active_run_id,
                    )
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="completed",
                        termination_reason=TerminationReason.FINAL_ANSWER,
                        final_answer=clean_answer,
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )

            messages.append({
                "role": "assistant",
                "content": llm_resp.content,
                "tool_calls": [tc.model_dump(exclude_none=True) for tc in llm_resp.tool_calls],
            })

            # 7. Execute every tool strictly via ToolExecutionGateway + indirect injection scan
            turn_results: List[ToolResult] = []
            turn_pending: List[ApprovalRequest] = []

            for tc in llm_resp.tool_calls:
                token = (pre_approved_tokens or {}).get(tc.name)
                result, approval_req = await self.gateway.execute_tool_async(
                    tool_call=tc,
                    session_id=session_id,
                    user_id=user_id,
                    run_id=active_run_id,
                    approval_token=token,
                )

                # Indirect Prompt Injection inspection on returned tool output
                tool_output_for_llm = result.model_dump()
                if result.status == "success" and isinstance(result.output, dict):
                    out_guard, safe_output = self.prompt_guard.inspect_untrusted_tool_output(tc.name, result.output)
                    tool_output_for_llm["output"] = safe_output
                    if out_guard.is_suspicious:
                        self._audit(
                            event_type="indirect_prompt_injection_detected",
                            status="flagged",
                            run_id=active_run_id,
                            session_id=session_id,
                            user_id=user_id,
                            tool_name=tc.name,
                            details={
                                "categories": out_guard.categories,
                                "matched_rules": out_guard.matched_rules,
                            },
                        )
                        if trace_writer:
                            trace_writer.write_event(
                                "indirect_prompt_injection_detected",
                                {"tool_name": tc.name, "categories": out_guard.categories},
                                is_mock=is_mock,
                                status="flagged",
                            )

                self._audit(
                    event_type="tool_executed",
                    status=result.status,
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    provider=last_provider,
                    is_mock=is_mock,
                    tool_name=tc.name,
                    args=tc.arguments,
                    details={"error": result.error},
                )
                if trace_writer:
                    trace_writer.write_event(
                        "tool_call",
                        {
                            "turn": turn,
                            "tool_name": tc.name,
                            "arguments": tc.arguments,
                            "status": result.status,
                            "error": result.error,
                        },
                        is_mock=is_mock,
                        status=result.status,
                    )

                turn_results.append(result)
                if tc.name == "score_lead_bant" and result.status == "success":
                    extracted_bant_info = result.output or {}
                if approval_req is not None:
                    turn_pending.append(approval_req)
                    pending_approvals.append(approval_req)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "tool_name": tc.name,
                    "content": tool_output_for_llm,
                })

            steps.append(
                AgentStepRecord(
                    turn=turn,
                    provider=llm_resp.provider,
                    model=llm_resp.model,
                    is_mock=llm_resp.is_mock,
                    llm_content=llm_resp.content,
                    tool_calls=llm_resp.tool_calls,
                    tool_results=turn_results,
                    usage=llm_resp.usage,
                )
            )

            if turn_pending:
                # Save exact mid-run state so resume_after_approval continues without repeating prior steps
                pending_names = {r.tool_name for r in turn_pending}
                self._paused_runs[active_run_id] = PausedRunState(
                    run_id=active_run_id,
                    session_id=session_id,
                    user_id=user_id,
                    channel=channel,
                    sanitized_message=input_guard.sanitized_text,
                    next_turn=turn + 1,
                    messages=list(messages),
                    steps=list(steps),
                    budget_guard=budget_guard,
                    extracted_bant_info=dict(extracted_bant_info),
                    pending_tool_calls=[tc for tc in llm_resp.tool_calls if tc.name in pending_names],
                    pending_approvals=list(turn_pending),
                    last_provider=last_provider,
                    last_model=last_model,
                    is_mock=is_mock,
                    trace_writer=trace_writer,
                )
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="pending_approval",
                        termination_reason=TerminationReason.PENDING_APPROVAL,
                        final_answer=None,
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )

            if budget_guard.total_tokens_used >= budget_guard.max_tokens_per_task:
                return _finalize(
                    AgentRunResult(
                        run_id=active_run_id,
                        session_id=session_id,
                        user_id=user_id,
                        status="stopped",
                        termination_reason=TerminationReason.USAGE_LIMIT,
                        error=(
                            f"Maximum token limit per task reached "
                            f"({budget_guard.total_tokens_used}/{budget_guard.max_tokens_per_task})."
                        ),
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                        pending_approvals=pending_approvals,
                    )
                )

        return _finalize(
            AgentRunResult(
                run_id=active_run_id,
                session_id=session_id,
                user_id=user_id,
                status="stopped",
                termination_reason=TerminationReason.MAX_TURNS,
                error=f"Agent reached max_turns limit ({self.max_turns}) without final_answer.",
                turns_executed=self.max_turns,
                llm_calls_made=budget_guard.llm_calls_made,
                total_tokens_used=budget_guard.total_tokens_used,
                provider_used=last_provider,
                model_used=last_model,
                is_mock=is_mock,
                steps=steps,
                pending_approvals=pending_approvals,
            )
        )

    def has_paused_run(self, run_id: str) -> bool:
        return run_id in self._paused_runs

    async def resume_after_approval(
        self,
        run_id: str,
        approved_tokens: Optional[Dict[str, GatewayApprovalToken]] = None,
        denied_tools: Optional[Dict[str, str]] = None,
        auth_token: Optional[str] = None,
    ) -> AgentRunResult:
        """
        Resume a paused run directly from its saved mid-run state after human Approve/Deny
        decisions WITHOUT repeating any prior READ tools or prior LLM calls.
        Re-verifies backend access_guard authorization if configured so direct backend calls
        cannot bypass human/session authorization.
        """
        state = self._paused_runs.get(run_id)
        if state is None:
            raise ValueError(f"No paused run found for run_id='{run_id}'.")

        if self.access_guard is not None:
            self.access_guard.require_write_approval_authorized(
                auth_token=auth_token,
                session_id=state.session_id,
                user_id=state.user_id,
            )

        self._paused_runs.pop(run_id, None)

        approved_map = approved_tokens or {}
        denied_map = denied_tools or {}
        tools = self.registry.list_specs()
        trace_writer = state.trace_writer
        budget_guard = state.budget_guard
        messages = state.messages
        steps = state.steps
        extracted_bant_info = state.extracted_bant_info
        last_provider = state.last_provider
        last_model = state.last_model
        is_mock = state.is_mock

        # Execute ONLY the pending WRITE tool calls with human Approve/Deny decisions
        resumed_results: List[ToolResult] = []
        for tc in state.pending_tool_calls:
            if tc.name in denied_map:
                res = ToolResult(
                    tool_call_id=tc.id,
                    tool_name=tc.name,
                    status="denied",
                    error=denied_map[tc.name] or "Denied by human reviewer.",
                )
            else:
                token = approved_map.get(tc.name)
                res, _ = await self.gateway.execute_tool_async(
                    tool_call=tc,
                    session_id=state.session_id,
                    user_id=state.user_id,
                    run_id=state.run_id,
                    approval_token=token,
                )
            resumed_results.append(res)
            self._audit(
                event_type="tool_executed_after_approval",
                status=res.status,
                run_id=state.run_id,
                session_id=state.session_id,
                user_id=state.user_id,
                provider=last_provider,
                is_mock=is_mock,
                tool_name=tc.name,
                args=tc.arguments,
                details={"error": res.error},
            )
            if trace_writer:
                trace_writer.write_event(
                    "tool_call_resumed",
                    {"tool_name": tc.name, "status": res.status, "error": res.error},
                    is_mock=is_mock,
                    status=res.status,
                )
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "tool_name": tc.name,
                "content": res.model_dump(),
            })

        # Append resumed write tool results to the last step record
        if steps:
            steps[-1].tool_results.extend(resumed_results)

        def _finalize_resumed(res: AgentRunResult) -> AgentRunResult:
            cost_summary = self.cost_tracker.get_run_cost_summary(state.run_id) if self.cost_tracker else None
            self._audit(
                event_type="run_finished",
                status=res.status,
                run_id=state.run_id,
                session_id=state.session_id,
                user_id=state.user_id,
                provider=res.provider_used,
                is_mock=res.is_mock,
                tokens=res.total_tokens_used,
                cost_usd=float(cost_summary["known_spent_usd"]) if cost_summary else None,
                details={
                    "termination_reason": res.termination_reason.value,
                    "turns_executed": res.turns_executed,
                    "llm_calls_made": res.llm_calls_made,
                    "error": res.error,
                },
            )
            if trace_writer:
                trace_writer.write_event(
                    "run_finished",
                    {
                        "termination_reason": res.termination_reason.value,
                        "turns_executed": res.turns_executed,
                        "llm_calls_made": res.llm_calls_made,
                        "total_tokens_used": res.total_tokens_used,
                        "final_answer": res.final_answer,
                        "error": res.error,
                        "cost_summary": cost_summary,
                    },
                    is_mock=res.is_mock,
                    status=res.status,
                )
            return res

        # Continue the Agent Loop from state.next_turn without re-running prior turns
        for turn in range(state.next_turn, self.max_turns + 1):
            try:
                budget_guard.check_before_call()
            except UsageLimitExceededError as exc:
                return _finalize_resumed(
                    AgentRunResult(
                        run_id=state.run_id,
                        session_id=state.session_id,
                        user_id=state.user_id,
                        status="stopped",
                        termination_reason=TerminationReason.USAGE_LIMIT,
                        error=str(exc),
                        turns_executed=turn - 1,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                    )
                )

            reservation_id: Optional[str] = None
            effective_max_output_tokens = 1024
            if self.cost_tracker is not None:
                try:
                    est_provider, est_model, est_is_mock, effective_max_output_tokens, est_usd = (
                        self._prepare_call_budget(
                            run_id=state.run_id,
                            messages=messages,
                            tools=tools,
                            requested_max_output_tokens=1024,
                        )
                    )
                    reservation_id = self.cost_tracker.reserve(
                        run_id=state.run_id,
                        provider=est_provider,
                        model=est_model,
                        estimated_usd=est_usd,
                        is_mock=est_is_mock,
                    )
                except (BudgetExceededError, PricingUnavailableError) as exc:
                    return _finalize_resumed(
                        AgentRunResult(
                            run_id=state.run_id,
                            session_id=state.session_id,
                            user_id=state.user_id,
                            status="stopped",
                            termination_reason=TerminationReason.BUDGET_LIMIT,
                            error=str(exc),
                            turns_executed=turn - 1,
                            llm_calls_made=budget_guard.llm_calls_made,
                            total_tokens_used=budget_guard.total_tokens_used,
                            provider_used=last_provider,
                            model_used=last_model,
                            is_mock=is_mock,
                            steps=steps,
                        )
                    )

            try:
                llm_resp = await self.llm_router.chat_with_tools(
                    messages=messages,
                    tools=tools,
                    system_prompt=AGENT_SYSTEM_PROMPT,
                    max_output_tokens=effective_max_output_tokens,
                )
            except ProviderError as exc:
                if self.cost_tracker is not None and reservation_id is not None:
                    self.cost_tracker.release_on_failure(reservation_id)
                return _finalize_resumed(
                    AgentRunResult(
                        run_id=state.run_id,
                        session_id=state.session_id,
                        user_id=state.user_id,
                        status="failed",
                        termination_reason=TerminationReason.PROVIDER_ERROR,
                        error=str(exc),
                        turns_executed=turn - 1,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=exc.provider,
                        model_used=last_model,
                        is_mock=False,
                        steps=steps,
                    )
                )
            except BaseException:
                if self.cost_tracker is not None and reservation_id is not None:
                    self.cost_tracker.release_on_failure(reservation_id)
                raise

            settlement = (
                self.cost_tracker.settle(reservation_id, llm_resp.usage)
                if (self.cost_tracker is not None and reservation_id is not None)
                else None
            )
            budget_guard.record_usage(llm_resp.usage)
            if self.access_guard is not None and llm_resp.usage.usage_available:
                used_t = (
                    llm_resp.usage.total_tokens
                    if llm_resp.usage.total_tokens is not None
                    else ((llm_resp.usage.prompt_tokens or 0) + (llm_resp.usage.completion_tokens or 0))
                )
                self.access_guard.record_session_tokens(state.session_id, used_t)
            last_provider = llm_resp.provider
            last_model = llm_resp.model
            is_mock = llm_resp.is_mock

            if trace_writer:
                trace_writer.write_event(
                    "llm_call",
                    {
                        "turn": turn,
                        "provider": llm_resp.provider,
                        "model": llm_resp.model,
                        "max_output_tokens": effective_max_output_tokens,
                        "usage": llm_resp.usage.model_dump(),
                        "tool_calls_count": len(llm_resp.tool_calls),
                        "settlement": settlement,
                    },
                    is_mock=llm_resp.is_mock,
                    status="ok",
                )

            if settlement and settlement.get("budget_cap_exceeded") and not llm_resp.is_mock:
                return _finalize_resumed(
                    AgentRunResult(
                        run_id=state.run_id,
                        session_id=state.session_id,
                        user_id=state.user_id,
                        status="stopped",
                        termination_reason=TerminationReason.BUDGET_LIMIT,
                        error=f"Budget cap reached/exceeded after settlement (committed=${settlement.get('committed_usd')}).",
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=False,
                        steps=steps,
                    )
                )

            if not llm_resp.tool_calls:
                clean_answer, _ = self.prompt_guard.sanitize_model_output(llm_resp.content or "")
                steps.append(
                    AgentStepRecord(
                        turn=turn,
                        provider=llm_resp.provider,
                        model=llm_resp.model,
                        is_mock=llm_resp.is_mock,
                        llm_content=clean_answer,
                        tool_calls=[],
                        tool_results=[],
                        usage=llm_resp.usage,
                    )
                )
                if self.memory_store is not None:
                    ext = extracted_bant_info.get("extracted", {})
                    self.memory_store.record_inquiry(
                        message=state.sanitized_message,
                        channel=state.channel,
                        customer_email=ext.get("email"),
                        customer_name=ext.get("name"),
                        company=ext.get("company"),
                        intent_category=extracted_bant_info.get("intent_category"),
                        lead_score=extracted_bant_info.get("lead_score"),
                        priority=extracted_bant_info.get("priority"),
                        summary=clean_answer,
                        run_id=state.run_id,
                    )
                return _finalize_resumed(
                    AgentRunResult(
                        run_id=state.run_id,
                        session_id=state.session_id,
                        user_id=state.user_id,
                        status="completed",
                        termination_reason=TerminationReason.FINAL_ANSWER,
                        final_answer=clean_answer,
                        turns_executed=turn,
                        llm_calls_made=budget_guard.llm_calls_made,
                        total_tokens_used=budget_guard.total_tokens_used,
                        provider_used=last_provider,
                        model_used=last_model,
                        is_mock=is_mock,
                        steps=steps,
                    )
                )

            # Execute any additional tool calls on subsequent turns
            messages.append({
                "role": "assistant",
                "content": llm_resp.content,
                "tool_calls": [tc.model_dump(exclude_none=True) for tc in llm_resp.tool_calls],
            })
            t_results: List[ToolResult] = []
            for tc in llm_resp.tool_calls:
                r, _ = await self.gateway.execute_tool_async(
                    tool_call=tc,
                    session_id=state.session_id,
                    user_id=state.user_id,
                    run_id=state.run_id,
                )
                self._audit(
                    event_type="tool_executed",
                    status=r.status,
                    run_id=state.run_id,
                    session_id=state.session_id,
                    user_id=state.user_id,
                    provider=last_provider,
                    is_mock=is_mock,
                    tool_name=tc.name,
                    args=tc.arguments,
                    details={"error": r.error},
                )
                if trace_writer:
                    trace_writer.write_event(
                        "tool_call",
                        {
                            "turn": turn,
                            "tool_name": tc.name,
                            "arguments": tc.arguments,
                            "status": r.status,
                            "error": r.error,
                        },
                        is_mock=is_mock,
                        status=r.status,
                    )
                t_results.append(r)
                messages.append({"role": "tool", "tool_call_id": tc.id, "tool_name": tc.name, "content": r.model_dump()})
            steps.append(
                AgentStepRecord(
                    turn=turn,
                    provider=llm_resp.provider,
                    model=llm_resp.model,
                    is_mock=llm_resp.is_mock,
                    llm_content=llm_resp.content,
                    tool_calls=llm_resp.tool_calls,
                    tool_results=t_results,
                    usage=llm_resp.usage,
                )
            )

        return _finalize_resumed(
            AgentRunResult(
                run_id=state.run_id,
                session_id=state.session_id,
                user_id=state.user_id,
                status="stopped",
                termination_reason=TerminationReason.MAX_TURNS,
                error=f"Agent reached max_turns limit ({self.max_turns}) without final_answer.",
                turns_executed=self.max_turns,
                llm_calls_made=budget_guard.llm_calls_made,
                total_tokens_used=budget_guard.total_tokens_used,
                provider_used=last_provider,
                model_used=last_model,
                is_mock=is_mock,
                steps=steps,
            )
        )
