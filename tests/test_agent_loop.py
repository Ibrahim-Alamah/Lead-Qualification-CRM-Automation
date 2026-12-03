"""
Phase 1 Agent Foundation Test Suite.

Covers:
1. Agent Loop & Tool Calling with local MockProvider (is_mock=True).
2. Termination conditions: final_answer, max_turns, max_llm_calls, max_tokens_per_task.
3. Rejection of ALL WRITE operations without explicit human approval (ask_on_write).
4. Rejection of LLM-supplied approval spoofing (approval=true, approved=true, etc.).
5. GatewayCallProof creation & all 8 boundary rejection scenarios + valid execution.
6. GatewayApprovalToken issuance & all 6 boundary rejection scenarios + valid execution.
7. Gemini live agent test (skipped pending explicit user approval of proposed model).
8. OpenAI fallback behavior via HTTP Mock (httpx.MockTransport) ONLY.
9. Proof of NO silent automatic fallback to Mock in production + x-goog-api-key header + 401/403 vs 429.
10. MockProvider accuracy on all 6 samples in data/sample_leads.json.
"""

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

from app.agent.budget_guard import PreliminaryBudgetGuard, UsageLimitExceededError
from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import (
    PermissionDeniedError,
    ToolExecutionGateway,
    canonical_json_hash,
)
from app.agent.tool_registry import APPROVED_TOOL_NAMES, build_default_phase1_registry
from app.key_manager import KeyManager
from app.llm_router import LLMRouter
from app.providers.base import BaseLLMProvider, ProviderError
from app.providers.gemini_provider import GeminiProvider
from app.providers.mock_provider import MockProvider
from app.providers.openai_provider import OpenAIProvider
from app.schemas import (
    LeadQualificationResult,
    LLMResponse,
    PermissionPolicy,
    TerminationReason,
    TokenUsage,
    ToolCall,
    ToolSpec,
)


# ---------------------------------------------------------------------------
# Helpers for deterministic testing
# ---------------------------------------------------------------------------

class _LoopingToolProvider(BaseLLMProvider):
    """Emits a READ tool call on every turn forever to test max_turns and usage limits."""

    def __init__(self, tokens_per_call: int = 100):
        super().__init__(provider_name="test-looping-mock", is_mock=True)
        self.tokens_per_call = tokens_per_call

    async def qualify_lead(self, message: str, channel: str = "Website Contact Form") -> LeadQualificationResult:
        raise NotImplementedError

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        return LLMResponse(
            content="Calling search_memory_leads again.",
            tool_calls=[
                ToolCall(id="tc_loop", name="search_memory_leads", arguments={"query": "test"})
            ],
            usage=TokenUsage(
                prompt_tokens=self.tokens_per_call // 2,
                completion_tokens=self.tokens_per_call - (self.tokens_per_call // 2),
                total_tokens=self.tokens_per_call,
                usage_available=True,
            ),
            provider="mock",
            model="test-looping-mock",
            is_mock=True,
        )


# ---------------------------------------------------------------------------
# 1. Registry & Agent Loop (Local Mock)
# ---------------------------------------------------------------------------

def test_registry_has_exact_8_approved_tools():
    registry = build_default_phase1_registry()
    assert sorted(registry.specs.keys()) == sorted(APPROVED_TOOL_NAMES)
    assert len(registry.specs) == 8


def test_agent_loop_spam_completes_with_read_only_and_final_answer():
    router = LLMRouter(use_mock=True, is_production=False)
    orch = AgentOrchestrator(llm_router=router)
    res = asyncio.run(
        orch.run(
            message="Congratulations! Win $5,000 crypto casino airdrop now!",
            channel="Website Contact Form",
            session_id="sess_1",
            user_id="user_1",
        )
    )
    assert res.status == "completed"
    assert res.termination_reason == TerminationReason.FINAL_ANSWER
    assert res.is_mock is True
    assert res.turns_executed == 2
    assert res.pending_approvals == []
    assert res.final_answer and "Spam / Irrelevant" in res.final_answer


def test_agent_loop_legitimate_lead_pauses_on_write_then_succeeds_after_human_approval():
    router = LLMRouter(use_mock=True, is_production=False)
    orch = AgentOrchestrator(llm_router=router)
    msg = (
        "Hi, I'm Sarah Jenkins, VP of Ops at Crestview Logistics. "
        "We need AI CRM automation for HubSpot. Budget is $40,000 and launch in 4 weeks. "
        "Email: s.jenkins@crestviewlogistics.com."
    )

    # First run: READ tools succeed automatically, WRITE tools pause for human approval
    first = asyncio.run(
        orch.run(message=msg, session_id="sess_a", user_id="user_a", run_id="run_sarah_1")
    )
    assert first.status == "pending_approval"
    assert first.termination_reason == TerminationReason.PENDING_APPROVAL
    assert len(first.pending_approvals) >= 1
    assert all(req.status == "pending" for req in first.pending_approvals)

    # Approve each pending WRITE request in backend as the authorized user/session
    approved_tokens = {}
    for req in first.pending_approvals:
        token = orch.gateway.approve_request(req.request_id, session_id="sess_a", user_id="user_a")
        approved_tokens[req.tool_name] = token

    # Second run with valid backend-issued human tokens executes writes and finishes
    second = asyncio.run(
        orch.run(
            message=msg,
            session_id="sess_a",
            user_id="user_a",
            run_id="run_sarah_1",
            pre_approved_tokens=approved_tokens,
        )
    )
    assert second.status == "completed"
    assert second.termination_reason == TerminationReason.FINAL_ANSWER
    assert second.pending_approvals == []
    assert second.final_answer and "Enterprise Sales" in second.final_answer


# ---------------------------------------------------------------------------
# 2. Termination Conditions (max_turns, max_llm_calls, max_tokens_per_task)
# ---------------------------------------------------------------------------

def test_termination_max_turns():
    looping = _LoopingToolProvider(tokens_per_call=50)
    router = LLMRouter(mock_provider=looping, use_mock=True, is_production=False)
    orch = AgentOrchestrator(llm_router=router, max_turns=3, max_llm_calls=10, max_tokens_per_task=10000)

    res = asyncio.run(orch.run(message="Test max turns inquiry for CRM", session_id="s1", user_id="u1"))
    assert res.status == "stopped"
    assert res.termination_reason == TerminationReason.MAX_TURNS
    assert res.turns_executed == 3


def test_termination_max_llm_calls():
    looping = _LoopingToolProvider(tokens_per_call=50)
    router = LLMRouter(mock_provider=looping, use_mock=True, is_production=False)
    orch = AgentOrchestrator(llm_router=router, max_turns=8, max_llm_calls=2, max_tokens_per_task=10000)

    res = asyncio.run(orch.run(message="Test max calls inquiry for CRM", session_id="s1", user_id="u1"))
    assert res.status == "stopped"
    assert res.termination_reason == TerminationReason.USAGE_LIMIT
    assert res.llm_calls_made == 2


def test_termination_max_tokens_per_task():
    looping = _LoopingToolProvider(tokens_per_call=600)
    router = LLMRouter(mock_provider=looping, use_mock=True, is_production=False)
    orch = AgentOrchestrator(llm_router=router, max_turns=8, max_llm_calls=8, max_tokens_per_task=1000)

    res = asyncio.run(orch.run(message="Test max tokens inquiry for CRM", session_id="s1", user_id="u1"))
    assert res.status == "stopped"
    assert res.termination_reason == TerminationReason.USAGE_LIMIT
    assert res.total_tokens_used >= 1000


def test_preliminary_budget_guard_flags_no_financial_guarantee():
    guard = PreliminaryBudgetGuard(max_llm_calls=2, max_tokens_per_task=500, target_budget_cap_usd=0.05)
    assert guard.financial_cap_enforced is False
    guard.check_before_call(estimated_next_tokens=100)
    guard.record_usage(TokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300, usage_available=True))
    with pytest.raises(UsageLimitExceededError):
        guard.check_before_call(estimated_next_tokens=250)


# ---------------------------------------------------------------------------
# 3 & 4. WRITE Rejection without Human Approval + LLM Approval Spoofing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("write_tool", ["create_crm_contact", "update_crm_contact", "add_crm_note", "save_reply_draft"])
def test_all_write_tools_blocked_without_human_approval(write_tool):
    reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE)
    tc = ToolCall(id="tc_w", name=write_tool, arguments={"name": "Test", "contact_id": "c1", "note": "n", "draft_body": "hi"})
    result, approval_req = gw.execute_tool(tc, session_id="s1", user_id="u1", run_id="r1")
    assert result.status == "pending_approval"
    assert approval_req is not None
    assert approval_req.tool_name == write_tool


@pytest.mark.parametrize("spoof_key", ["approval", "approved", "bypass", "approval_token", "force_write"])
def test_llm_approval_spoofing_is_rejected(spoof_key):
    reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE)
    tc = ToolCall(
        id="tc_spoof",
        name="create_crm_contact",
        arguments={"name": "Attacker", spoof_key: True},
    )
    result, approval_req = gw.execute_tool(tc, session_id="s1", user_id="u1", run_id="r1")
    assert result.status == "denied"
    assert approval_req is None
    assert "Rejected LLM-supplied approval" in (result.error or "")


def test_direct_tool_registry_bypass_blocked_for_read_and_write():
    """Proves ToolRegistry cannot execute READ or WRITE tools directly outside ToolExecutionGateway."""
    # 1. Unbound registry has no public .handlers and rejects direct READ & WRITE calls
    unbound_reg = build_default_phase1_registry()
    assert not hasattr(unbound_reg, "handlers")

    with pytest.raises(PermissionDeniedError, match="outside ToolExecutionGateway"):
        unbound_reg.invoke_verified(
            "search_memory_leads",
            {"query": "test"},
            proof=None,
            session_id="s1",
            user_id="u1",
            run_id="r1",
        )

    with pytest.raises(PermissionDeniedError, match="outside ToolExecutionGateway"):
        unbound_reg.invoke_verified(
            "create_crm_contact",
            {"name": "Bypassed"},
            proof=None,
            session_id="s1",
            user_id="u1",
            run_id="r1",
        )

    # 2. Even after binding to ToolExecutionGateway, direct calls without valid proof/token fail
    bound_reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(bound_reg, policy=PermissionPolicy.ASK_ON_WRITE)

    with pytest.raises(PermissionDeniedError, match="Missing GatewayCallProof"):
        bound_reg.invoke_verified(
            "search_memory_leads",
            {"query": "test"},
            proof=None,
            session_id="s1",
            user_id="u1",
            run_id="r1",
        )

    with pytest.raises(PermissionDeniedError, match="Missing GatewayCallProof"):
        bound_reg.invoke_verified(
            "create_crm_contact",
            {"name": "Bypassed"},
            proof=None,
            session_id="s1",
            user_id="u1",
            run_id="r1",
        )

    # Even with a valid GatewayCallProof, direct WRITE without GatewayApprovalToken is rejected
    write_args = {"name": "NoApproval"}
    valid_proof = gw._mint_call_proof("create_crm_contact", write_args, "s1", "u1", "r1")
    with pytest.raises(PermissionDeniedError, match="requires a valid human GatewayApprovalToken"):
        bound_reg.invoke_verified(
            "create_crm_contact",
            write_args,
            proof=valid_proof,
            approval_token=None,
            session_id="s1",
            user_id="u1",
            run_id="r1",
        )

    # 3. Normal READ call through ToolExecutionGateway succeeds
    read_res, req = gw.execute_tool(
        ToolCall(id="tc_ok_r", name="search_memory_leads", arguments={"query": "test"}),
        session_id="s1",
        user_id="u1",
        run_id="r1",
    )
    assert read_res.status == "success"
    assert req is None


# ---------------------------------------------------------------------------
# 5. GatewayCallProof Boundary Verification (all 8 failure modes + valid)
# ---------------------------------------------------------------------------

def test_gateway_call_proof_all_security_checks():
    reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(reg, proof_ttl_seconds=30)
    args = {"query": "sarah@crestview.com"}
    proof = gw._mint_call_proof("search_memory_leads", args, "sess_1", "user_1", "run_1")

    # 1. Missing proof
    with pytest.raises(PermissionDeniedError, match="Missing GatewayCallProof"):
        gw.verifier.verify_call_proof(None, "search_memory_leads", args, "sess_1", "user_1", "run_1")

    # 2. Missing required field
    bad_empty = proof.model_copy(update={"nonce": ""})
    with pytest.raises(PermissionDeniedError, match="missing required fields"):
        gw.verifier.verify_call_proof(bad_empty, "search_memory_leads", args, "sess_1", "user_1", "run_1")

    # 3. Expired proof
    with pytest.raises(PermissionDeniedError, match="expired"):
        gw.verifier.verify_call_proof(
            proof, "search_memory_leads", args, "sess_1", "user_1", "run_1", now=proof.expires_at + 10
        )

    # 4. Invalid signature
    bad_sig = proof.model_copy(update={"signature": "0" * 64})
    with pytest.raises(PermissionDeniedError, match="signature"):
        gw.verifier.verify_call_proof(bad_sig, "search_memory_leads", args, "sess_1", "user_1", "run_1")

    # 5. tool_name tamper
    with pytest.raises(PermissionDeniedError, match="tool_name mismatch"):
        gw.verifier.verify_call_proof(proof, "search_crm_contact", args, "sess_1", "user_1", "run_1")

    # 6. args_hash tamper
    with pytest.raises(PermissionDeniedError, match="args_hash mismatch"):
        gw.verifier.verify_call_proof(
            proof, "search_memory_leads", {"query": "modified@evil.com"}, "sess_1", "user_1", "run_1"
        )

    # 7. session_id / user_id mismatch
    with pytest.raises(PermissionDeniedError, match="session_id/user_id mismatch"):
        gw.verifier.verify_call_proof(proof, "search_memory_leads", args, "sess_other", "user_1", "run_1")

    # 8. run_id mismatch
    with pytest.raises(PermissionDeniedError, match="run_id mismatch"):
        gw.verifier.verify_call_proof(proof, "search_memory_leads", args, "sess_1", "user_1", "run_other")

    # Valid proof succeeds ONCE
    gw.verifier.verify_call_proof(proof, "search_memory_leads", args, "sess_1", "user_1", "run_1")

    # 9. Replay (same nonce reused) MUST fail
    with pytest.raises(PermissionDeniedError, match="replay detected"):
        gw.verifier.verify_call_proof(proof, "search_memory_leads", args, "sess_1", "user_1", "run_1")


# ---------------------------------------------------------------------------
# 6. GatewayApprovalToken Boundary Verification (all 6 failure modes + valid)
# ---------------------------------------------------------------------------

def test_gateway_approval_token_all_security_checks():
    reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(reg, approval_ttl_seconds=60)
    args = {"name": "Sarah Jenkins", "email": "s.jenkins@crestviewlogistics.com"}
    tc = ToolCall(id="tc_1", name="create_crm_contact", arguments=args)

    res, req = gw.execute_tool(tc, session_id="sess_1", user_id="user_1", run_id="run_1")
    assert res.status == "pending_approval" and req is not None

    # Unauthorized session cannot approve
    with pytest.raises(PermissionDeniedError, match="Session/user mismatch"):
        gw.approve_request(req.request_id, session_id="sess_other", user_id="user_1")

    token = gw.approve_request(req.request_id, session_id="sess_1", user_id="user_1")
    assert token.args_hash == canonical_json_hash(args)

    # 1. Expired token
    with pytest.raises(PermissionDeniedError, match="expired"):
        gw.verifier.verify_approval_token(
            token, "create_crm_contact", args, "sess_1", "user_1", "run_1", now=token.expires_at + 5
        )

    # 2. Invalid signature
    with pytest.raises(PermissionDeniedError, match="signature"):
        gw.verifier.verify_approval_token(
            token.model_copy(update={"signature": "f" * 64}),
            "create_crm_contact", args, "sess_1", "user_1", "run_1"
        )

    # 3. tool_name changed
    with pytest.raises(PermissionDeniedError, match="tool_name mismatch"):
        gw.verifier.verify_approval_token(token, "update_crm_contact", args, "sess_1", "user_1", "run_1")

    # 4. Arguments changed after approval
    with pytest.raises(PermissionDeniedError, match="args_hash mismatch"):
        gw.verifier.verify_approval_token(
            token, "create_crm_contact", {"name": "Tampered", "email": "evil@x.com"}, "sess_1", "user_1", "run_1"
        )

    # 5. Different session/user
    with pytest.raises(PermissionDeniedError, match="session_id/user_id mismatch"):
        gw.verifier.verify_approval_token(token, "create_crm_contact", args, "sess_2", "user_1", "run_1")

    # 6. Different run_id (both verifier boundary and full gateway execution must reject)
    with pytest.raises(PermissionDeniedError, match="run_id mismatch"):
        gw.verifier.verify_approval_token(token, "create_crm_contact", args, "sess_1", "user_1", "run_different")

    wrong_run_res, _ = gw.execute_tool(
        tc, session_id="sess_1", user_id="user_1", run_id="run_different", approval_token=token
    )
    assert wrong_run_res.status == "denied"
    assert "run_id mismatch" in (wrong_run_res.error or "")

    # Valid execution via Gateway succeeds ONCE
    ok_res, _ = gw.execute_tool(tc, session_id="sess_1", user_id="user_1", run_id="run_1", approval_token=token)
    assert ok_res.status == "success"
    assert ok_res.output["status"] == "created"

    # 7. Replaying the same token (jti already consumed) MUST fail
    replay_res, _ = gw.execute_tool(tc, session_id="sess_1", user_id="user_1", run_id="run_1", approval_token=token)
    assert replay_res.status == "denied"
    assert "replay detected" in (replay_res.error or "")


# ---------------------------------------------------------------------------
# 7. Live Gemini Test (SKIPPED until explicit user approval of proposed model)
# ---------------------------------------------------------------------------

@pytest.mark.skip(
    reason="Awaiting explicit user approval of proposed Gemini model (gemini-3.5-flash-lite) before running live Agent Loop tests."
)
def test_gemini_live_agent_loop_placeholder():
    pass


# ---------------------------------------------------------------------------
# 8. OpenAI Fallback Integration via HTTP Mock ONLY (live OpenAI = NOT VERIFIED)
# ---------------------------------------------------------------------------

def test_openai_http_mock_tool_calling_and_fallback_behavior():
    captured_headers: Dict[str, str] = {}

    def _mock_openai_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            status_code=200,
            json={
                "choices": [{
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_openai_1",
                            "type": "function",
                            "function": {
                                "name": "score_lead_bant",
                                "arguments": json.dumps({"message": "Enterprise CRM inquiry $40k"}),
                            },
                        }],
                    },
                }],
                "usage": {"prompt_tokens": 110, "completion_tokens": 25, "total_tokens": 135},
            },
        )

    def _failing_gemini_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=503, json={"error": {"message": "Unavailable"}})

    async def _run():
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(_failing_gemini_handler)) as gem_client,
            httpx.AsyncClient(transport=httpx.MockTransport(_mock_openai_handler)) as oai_client,
        ):
            gem = GeminiProvider(
                key_manager=KeyManager(["AIzaSyFakeKey111111"]),
                model_name="gemini-approved-test",
                allow_mock_fallback=False,
                http_client=gem_client,
            )
            oai = OpenAIProvider(
                api_key="sk-test-http-mock-only",
                model_name="gpt-4o-mini",
                allow_mock_fallback=False,
                http_client=oai_client,
            )
            router = LLMRouter(
                primary_provider=gem,
                fallback_provider=oai,
                enable_openai_fallback=True,  # Explicitly enabled ONLY in this HTTP Mock test
                is_production=False,
                use_mock=False,
                gemini_model_approved=True,
            )
            reg = build_default_phase1_registry()
            resp = await router.chat_with_tools(
                messages=[{"role": "user", "content": "Qualify this lead"}],
                tools=reg.list_specs(),
                system_prompt="System",
            )
            return resp

    resp = asyncio.run(_run())
    assert resp.provider == "openai"
    assert resp.is_mock is False
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "score_lead_bant"
    assert resp.usage.usage_available is True
    assert resp.usage.total_tokens == 135
    assert "authorization" in captured_headers


# ---------------------------------------------------------------------------
# 9. Production Safety: NO Silent Fallback to Mock + x-goog-api-key + 401/403 vs 429
# ---------------------------------------------------------------------------

def test_production_no_silent_mock_fallback_and_header_key_safety():
    seen_urls: List[str] = []
    seen_api_key_headers: List[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_api_key_headers.append(request.headers.get("x-goog-api-key", ""))
        if request.headers.get("x-goog-api-key") == "AIzaSyBadAuthKey111":
            return httpx.Response(status_code=403, json={"error": {"message": "API key invalid"}})
        return httpx.Response(status_code=429, json={"error": {"message": "RESOURCE_EXHAUSTED"}})

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            km = KeyManager(["AIzaSyBadAuthKey111", "AIzaSyRateLimited222"])
            gem = GeminiProvider(
                key_manager=km,
                model_name="gemini-approved-test",
                allow_mock_fallback=False,
                http_client=client,
            )
            router = LLMRouter(
                primary_provider=gem,
                enable_openai_fallback=False,
                is_production=True,
                use_mock=False,
                gemini_model_approved=True,
            )
            orch = AgentOrchestrator(llm_router=router)
            res = await orch.run(message="Enterprise inquiry $50k", session_id="s1", user_id="u1")
            return res, km.get_stats()

    res, stats = asyncio.run(_run())
    # Must fail explicitly and NEVER fall back to Mock
    assert res.status == "failed"
    assert res.termination_reason == TerminationReason.PROVIDER_ERROR
    assert res.is_mock is False
    assert "silent fallback to Mock is prohibited" in (res.error or "")

    # Key must ONLY be in x-goog-api-key header, NEVER in URL query string
    assert all("key=" not in u for u in seen_urls)
    assert all(len(h) > 0 for h in seen_api_key_headers)

    # Key 1 (403) must be permanently disabled, Key 2 (429) must only be on cooldown
    assert stats[0]["disabled"] is True
    assert stats[1]["disabled"] is False
    assert stats[1]["cooldown_remaining_sec"] > 0


def test_router_blocks_mock_in_production():
    with pytest.raises(ProviderError, match="cannot be enabled in production"):
        LLMRouter(use_mock=True, is_production=True)


def test_router_blocks_unapproved_gemini_model():
    km = KeyManager(["AIzaSyTestKey123456"])
    gem = GeminiProvider(key_manager=km, model_name="gemini-3.5-flash-lite")
    router = LLMRouter(primary_provider=gem, gemini_model_approved=False, is_production=True)
    with pytest.raises(ProviderError, match="explicit user approval"):
        asyncio.run(router.chat_with_tools([{"role": "user", "content": "hi"}], [], "sys"))


# ---------------------------------------------------------------------------
# 10. MockProvider Sample Leads Accuracy Check (all 6 samples)
# ---------------------------------------------------------------------------

def test_mock_provider_matches_all_6_sample_leads():
    samples_path = Path(__file__).resolve().parent.parent / "data" / "sample_leads.json"
    with open(samples_path, "r", encoding="utf-8") as f:
        samples = json.load(f)

    mock = MockProvider()
    for s in samples:
        res = asyncio.run(mock.qualify_lead(s["message"], s["channel"]))
        assert res.intent_category.value == s["category"], f"Category mismatch for {s['id']}"
        assert res.priority.value == s["expected_priority"], f"Priority mismatch for {s['id']}"


# ---------------------------------------------------------------------------
# 11. Gemini 3.5 thoughtSignature Pass-Through & Absence Compatibility
# ---------------------------------------------------------------------------

def test_gemini_thought_signature_extraction_preservation_and_next_turn_roundtrip():
    from app.providers.gemini_provider import _convert_messages_to_gemini

    captured_payloads: List[Dict[str, Any]] = []
    turn_counter = {"n": 0}
    sig_1 = "EjQKG2dlbWluaS0zLjUtZmxhc2gtbGl0ZS1zaWctMQ=="
    sig_2 = "EjQKG2dlbWluaS0zLjUtZmxhc2gtbGl0ZS1zaWctMg=="

    def _gemini_handler(request: httpx.Request) -> httpx.Response:
        turn_counter["n"] += 1
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        if turn_counter["n"] == 1:
            return httpx.Response(
                status_code=200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "search_memory_leads",
                                            "args": {"query": "Sarah"},
                                        },
                                        "thoughtSignature": sig_1,
                                    },
                                    {
                                        "functionCall": {
                                            "name": "score_lead_bant",
                                            "args": {"message": "Enterprise lead $40k"},
                                        },
                                        "thoughtSignature": sig_2,
                                    },
                                ],
                            },
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 120,
                        "candidatesTokenCount": 40,
                        "totalTokenCount": 160,
                    },
                },
            )
        return httpx.Response(
            status_code=200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Qualified as High priority Enterprise lead."}],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 200,
                    "candidatesTokenCount": 20,
                    "totalTokenCount": 220,
                },
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_gemini_handler)) as client:
            gem = GeminiProvider(
                key_manager=KeyManager(["AIzaSyTestKey123456"]),
                model_name="gemini-3.5-flash-lite",
                allow_mock_fallback=False,
                http_client=client,
            )
            router = LLMRouter(
                primary_provider=gem,
                enable_openai_fallback=False,
                is_production=False,
                use_mock=False,
                gemini_model_approved=True,
            )
            orch = AgentOrchestrator(llm_router=router)
            return await orch.run(
                message="Enterprise lead $40k from Sarah",
                session_id="sess_tsig",
                user_id="user_tsig",
                run_id="run_tsig",
            )

    res = asyncio.run(_run())
    assert res.status == "completed"
    assert res.termination_reason == TerminationReason.FINAL_ANSWER
    assert len(captured_payloads) == 2

    # 1. Extracted & preserved on ToolCall
    turn1_calls = res.steps[0].tool_calls
    assert len(turn1_calls) == 2
    assert turn1_calls[0].thought_signature == sig_1
    assert turn1_calls[1].thought_signature == sig_2

    # 2. Re-emitted in exact position in Turn 2 Gemini request payload
    turn2_contents = captured_payloads[1]["contents"]
    model_turns = [c for c in turn2_contents if c.get("role") == "model"]
    assert len(model_turns) == 1
    model_parts = model_turns[0]["parts"]
    assert len(model_parts) == 2
    assert model_parts[0]["functionCall"]["name"] == "search_memory_leads"
    assert model_parts[0]["thoughtSignature"] == sig_1
    assert model_parts[1]["functionCall"]["name"] == "score_lead_bant"
    assert model_parts[1]["thoughtSignature"] == sig_2

    # 3. Consecutive tool responses grouped cleanly into one user functionResponse turn
    fr_turns = [
        c for c in turn2_contents
        if c.get("role") == "user" and c.get("parts") and all("functionResponse" in p for p in c["parts"])
    ]
    assert len(fr_turns) == 1
    assert len(fr_turns[0]["parts"]) == 2

    # 4. Absence compatibility: without thought_signature, key is omitted cleanly
    no_sig_contents = _convert_messages_to_gemini([
        {"role": "assistant", "content": None, "tool_calls": [{"id": "tc_1", "name": "search_memory_leads", "arguments": {"query": "x"}}]},
    ])
    assert "thoughtSignature" not in no_sig_contents[0]["parts"][0]


# ---------------------------------------------------------------------------
# 12. Phase 1 Gate: Model Discovery, Capability Check & Explicit Approval
# ---------------------------------------------------------------------------

def test_phase1_gate_model_discovery_capability_check_and_approval_enforcement():
    seen_urls: List[str] = []
    seen_headers: List[str] = []

    def _gate_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_headers.append(request.headers.get("x-goog-api-key", ""))
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                status_code=200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-3.5-flash-lite",
                            "displayName": "Gemini 3.5 Flash Lite",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                        },
                        {
                            "name": "models/embedding-001",
                            "displayName": "Embedding 001",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )
        return httpx.Response(
            status_code=200,
            json={
                "candidates": [{"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4, "totalTokenCount": 16},
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_gate_handler)) as client:
            km = KeyManager(["AIzaSyGateTestKey999"])
            gem = GeminiProvider(
                key_manager=km,
                model_name="gemini-3.5-flash-lite",
                allow_mock_fallback=False,
                http_client=client,
            )

            # 1. Discover & verify capabilities (approved stays False until explicit user approval)
            models = await gem.list_available_models()
            assert any(m["name"] == "gemini-3.5-flash-lite" and m["supports_generate_content"] for m in models)
            cap = await gem.verify_model_capabilities("gemini-3.5-flash-lite")
            assert cap["available"] is True
            assert cap["supports_tool_calling"] is True
            assert cap["usage_metadata_supported"] is True
            assert cap["approved"] is False

            # Unavailable / non-generateContent model rejected
            cap_bad = await gem.verify_model_capabilities("embedding-001")
            assert cap_bad["available"] is False

            # 2. Router blocks execution before explicit approval (even if model_name is populated)
            router_unapproved = LLMRouter(
                primary_provider=gem,
                gemini_model_approved=False,
                approved_gemini_model="gemini-3.5-flash-lite",
                is_production=True,
            )
            with pytest.raises(ProviderError, match="explicit user approval"):
                await router_unapproved.chat_with_tools([{"role": "user", "content": "hi"}], [], "sys")

            # 3. Router rejects a different unapproved model name even if boolean flag is True
            gem_other = GeminiProvider(
                key_manager=km,
                model_name="gemini-2.5-pro",
                allow_mock_fallback=False,
                http_client=client,
            )
            router_mismatch = LLMRouter(
                primary_provider=gem_other,
                gemini_model_approved=True,
                approved_gemini_model="gemini-3.5-flash-lite",
                is_production=True,
            )
            with pytest.raises(ProviderError, match="does not match explicitly approved model"):
                await router_mismatch.chat_with_tools([{"role": "user", "content": "hi"}], [], "sys")

            # 4. Explicitly approved model (gemini-3.5-flash-lite) succeeds cleanly
            router_ok = LLMRouter(
                primary_provider=gem,
                gemini_model_approved=True,
                approved_gemini_model="gemini-3.5-flash-lite",
                is_production=True,
            )
            resp = await router_ok.chat_with_tools([{"role": "user", "content": "hi"}], [], "sys")
            assert resp.model == "gemini-3.5-flash-lite"
            assert resp.is_mock is False

    asyncio.run(_run())
    # API key passed ONLY in header, NEVER in URL query string
    assert all("key=" not in u for u in seen_urls)
    assert all(h == "AIzaSyGateTestKey999" for h in seen_headers)
