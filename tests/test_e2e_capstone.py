"""
Phase 4 End-to-End Capstone & Streamlit Access Guard Test Suite.

Covers:
1. CapstoneAccessGuard (all 6 mandatory security checks: invalid code, expired/revoked
   session, tampered session/token forgery, unauthorized write approval, per-minute rate
   limiting & per-session cap, zero secret leakage).
2. Stateful mid-run pause & resume (Approve and Deny flows) proving prior READ steps and
   prior LLM calls are NOT repeated on resume.
3. End-to-End execution across 6 diverse customer inquiries from data/sample_leads.json
   via AgentOrchestrator + ToolExecutionGateway + Real MCP Server + SQLite + AuditLog +
   JSONLTraceWriter (local Mock mode, clearly separated from live Gemini).
4. Streamlit app module integrity and helper verification (no static/fake data).
"""

import asyncio
import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

import streamlit_app
from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import ToolExecutionGateway
from app.agent.tool_registry import build_default_phase1_registry
from app.config import PROJECT_ROOT
from app.governance.access_guard import (
    AccessDeniedError,
    CapstoneAccessGuard,
    RateLimitExceededError,
)
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import CostTracker
from app.governance.trace_writer import JSONLTraceWriter
from app.llm_router import LLMRouter
from app.mcp_client import ProjectMCPClient
from app.schemas import PermissionPolicy, TerminationReason
from app.storage.database import SQLiteDatabase
from app.storage.memory_store import SQLiteMemoryStore


# ---------------------------------------------------------------------------
# 1. CapstoneAccessGuard Security Tests (all 6 required scenarios)
# ---------------------------------------------------------------------------

def test_access_guard_blocks_invalid_missing_expired_and_forged_sessions():
    # Fail-closed when APP_ACCESS_CODE is empty
    empty_guard = CapstoneAccessGuard(access_code="")
    with pytest.raises(AccessDeniedError, match="not configured"):
        empty_guard.authenticate("anything", session_id="s1")

    guard = CapstoneAccessGuard(
        access_code="TOP_SECRET_DEMO_CODE_999",
        session_ttl_seconds=60,
        max_requests_per_minute=3,
        max_requests_per_session=5,
    )

    # 1. Wrong code rejected
    with pytest.raises(AccessDeniedError, match="Invalid access code"):
        guard.authenticate("wrong_code", session_id="sess_1", user_id="u1")

    # 2. Valid code mints backend-stored signed token
    t0 = 1_700_000_000.0
    auth = guard.authenticate("TOP_SECRET_DEMO_CODE_999", session_id="sess_1", user_id="u1", now=t0)
    assert auth.auth_token and "TOP_SECRET_DEMO_CODE_999" not in auth.auth_token

    # 3. Tampering with session_id or auth_token from browser MUST fail (session_id alone is NOT enough)
    with pytest.raises(AccessDeniedError):
        guard.require_authorized(None, "sess_1", user_id="u1", now=t0 + 1)
    with pytest.raises(AccessDeniedError):
        guard.require_authorized(auth.auth_token, "sess_forged", user_id="u1", now=t0 + 1)
    with pytest.raises(AccessDeniedError):
        guard.require_authorized(auth.auth_token + "tamper", "sess_1", user_id="u1", now=t0 + 1)
    with pytest.raises(AccessDeniedError):
        guard.require_authorized(auth.auth_token, "sess_1", user_id="wrong_user", now=t0 + 1)

    # 4. Write approval from unauthorized session MUST fail
    with pytest.raises(AccessDeniedError):
        guard.require_write_approval_authorized("fake_token", "sess_unauth", user_id="u1", now=t0 + 1)

    # 5. Valid session passes authorization & write-approval re-check
    assert guard.require_write_approval_authorized(auth.auth_token, "sess_1", user_id="u1", now=t0 + 10).session_id == "sess_1"

    # 6. Expired session MUST be rejected
    with pytest.raises(AccessDeniedError, match="expired"):
        guard.require_authorized(auth.auth_token, "sess_1", user_id="u1", now=t0 + 120)

    # 7. Revoked session MUST be rejected
    auth2 = guard.authenticate("TOP_SECRET_DEMO_CODE_999", session_id="sess_2", user_id="u1", now=t0)
    guard.revoke_session("sess_2")
    with pytest.raises(AccessDeniedError):
        guard.require_authorized(auth2.auth_token, "sess_2", user_id="u1", now=t0 + 1)


def test_access_guard_rate_limiting_and_per_session_limits():
    guard = CapstoneAccessGuard(
        access_code="DEMO_PASS_123",
        session_ttl_seconds=3600,
        max_requests_per_minute=2,
        max_requests_per_session=3,
    )
    t0 = 1_700_000_000.0
    auth = guard.authenticate("DEMO_PASS_123", session_id="sess_rl", user_id="u1", now=t0)

    # 2 requests in same minute succeed
    guard.check_and_record_request(auth.auth_token, "sess_rl", user_id="u1", now=t0 + 1)
    guard.check_and_record_request(auth.auth_token, "sess_rl", user_id="u1", now=t0 + 2)

    # 3rd request in same minute hits per-minute Rate Limit
    with pytest.raises(RateLimitExceededError, match="Rate limit exceeded"):
        guard.check_and_record_request(auth.auth_token, "sess_rl", user_id="u1", now=t0 + 10)

    # After 61 seconds, 3rd total request succeeds
    guard.check_and_record_request(auth.auth_token, "sess_rl", user_id="u1", now=t0 + 65)

    # 4th total request hits per-session limit (3/3)
    with pytest.raises(RateLimitExceededError, match="Session request limit reached"):
        guard.check_and_record_request(auth.auth_token, "sess_rl", user_id="u1", now=t0 + 130)


# ---------------------------------------------------------------------------
# 2. Stateful Mid-Run Resume (No Repeated Prior Steps) — Approve & Deny Flows
# ---------------------------------------------------------------------------

def test_stateful_resume_after_approve_and_deny_does_not_repeat_prior_steps(tmp_path):
    db = SQLiteDatabase(tmp_path / "resume_e2e.db")
    mem = SQLiteMemoryStore(db)
    audit = AuditLogRepository(db)
    cost = CostTracker(db, budget_cap_usd=Decimal("0.05"))
    traces_dir = tmp_path / "traces"

    inquiry = (
        "Hi, I'm Sarah Jenkins, VP of Revenue Operations at Crestview Logistics. "
        "We need AI qualification & HubSpot routing. Budget is $40,000, launching in 4 weeks. "
        "Email: s.jenkins@crestviewlogistics.com."
    )

    async def _run_approve_flow():
        reg = build_default_phase1_registry()
        gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
        router = LLMRouter(use_mock=True, is_production=False)
        orch = AgentOrchestrator(
            llm_router=router,
            tool_registry=reg,
            tool_gateway=gw,
            memory_store=mem,
            audit_log=audit,
            cost_tracker=cost,
            traces_dir=traces_dir,
        )

        async with ProjectMCPClient(
            db_path=str(db.db_path),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as mcp:
            gw.attach_mcp_client(mcp)

            paused = await orch.run(message=inquiry, session_id="s1", user_id="u1", run_id="run_resume_approve")
            assert paused.status == "pending_approval"
            assert paused.turns_executed == 2
            assert paused.llm_calls_made == 2
            assert orch.has_paused_run("run_resume_approve") is True

            tokens = {
                req.tool_name: gw.approve_request(req.request_id, session_id="s1", user_id="u1")
                for req in paused.pending_approvals
            }
            resumed = await orch.resume_after_approval(run_id="run_resume_approve", approved_tokens=tokens)
            assert resumed.status == "completed"
            assert resumed.termination_reason == TerminationReason.FINAL_ANSWER
            # Proves NO repeated turns/LLM calls: paused at 2 -> resumed with ONLY 1 final turn (total 3)!
            assert resumed.turns_executed == 3
            assert resumed.llm_calls_made == 3
            assert orch.has_paused_run("run_resume_approve") is False

            # Cannot re-resume the same run_id (prevents duplicate WRITE execution)
            with pytest.raises(ValueError, match="No paused run found"):
                await orch.resume_after_approval(run_id="run_resume_approve", approved_tokens=tokens)

            # Cannot reuse/transfer approval tokens from run_resume_approve into a different paused run
            paused_cross = await orch.run(
                message="Hi, I'm Alex Cross from CrossCorp. Budget $30,000, alex@crosscorp.com.",
                session_id="s1",
                user_id="u1",
                run_id="run_resume_cross_token",
            )
            assert paused_cross.status == "pending_approval"
            res_cross = await orch.resume_after_approval(
                run_id="run_resume_cross_token",
                approved_tokens=tokens,
            )
            assert res_cross.status == "completed"
            with db.read_connection() as conn:
                cross_cnt = conn.execute(
                    "SELECT COUNT(*) AS c FROM crm_contacts WHERE LOWER(email) = 'alex@crosscorp.com'"
                ).fetchone()["c"]
            assert cross_cnt == 0

            return resumed

    res_ok = asyncio.run(_run_approve_flow())
    assert res_ok.final_answer and "Enterprise Sales" in res_ok.final_answer

    # Test DENY flow: writes must NOT execute
    async def _run_deny_flow():
        reg = build_default_phase1_registry()
        gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
        router = LLMRouter(use_mock=True, is_production=False)
        orch = AgentOrchestrator(
            llm_router=router,
            tool_registry=reg,
            tool_gateway=gw,
            memory_store=mem,
            audit_log=audit,
            cost_tracker=cost,
            traces_dir=traces_dir,
        )
        async with ProjectMCPClient(
            db_path=str(db.db_path),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as mcp:
            gw.attach_mcp_client(mcp)
            paused = await orch.run(
                message="Hello, I'm David Miller from Miller Dental Clinics. Budget $4,000, david@millerdental.com.",
                session_id="s2",
                user_id="u2",
                run_id="run_resume_deny",
            )
            assert paused.status == "pending_approval"
            denied = {}
            for req in paused.pending_approvals:
                gw.deny_request(req.request_id, session_id="s2", user_id="u2", reason="Human denied write")
                denied[req.tool_name] = "Human denied write"

            resumed = await orch.resume_after_approval(run_id="run_resume_deny", denied_tools=denied)
            assert resumed.status == "completed"
            assert resumed.llm_calls_made == 3
            return resumed

    res_denied = asyncio.run(_run_deny_flow())
    assert "denied" in (res_denied.final_answer or "").lower()

    # Verify in SQLite that ZERO CRM contact or draft was persisted for the denied prospect
    with db.read_connection() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM crm_contacts WHERE LOWER(email) = 'david@millerdental.com'"
        ).fetchone()["c"]
        drf = conn.execute(
            "SELECT COUNT(*) AS c FROM crm_reply_drafts WHERE LOWER(recipient_email) = 'david@millerdental.com'"
        ).fetchone()["c"]
    assert cnt == 0
    assert drf == 0

    deny_events = [e["event_type"] for e in audit.get_events_for_run("run_resume_deny")]
    assert "approval_denied" in deny_events

    # Verify READ tools were NOT repeated on approve resume (only 1 search_memory_leads call total)
    read_calls = [tc.name for step in res_ok.steps for tc in step.tool_calls if tc.name == "search_memory_leads"]
    assert len(read_calls) == 1


def test_backend_access_guard_blocks_direct_orchestrator_and_resume_bypass_and_session_token_cap(tmp_path):
    """Proves CapstoneAccessGuard cannot be bypassed by calling AgentOrchestrator.run or resume_after_approval directly."""
    db = SQLiteDatabase(tmp_path / "backend_guard.db")
    audit = AuditLogRepository(db)
    guard = CapstoneAccessGuard(
        access_code="BACKEND_SECRET_777",
        session_ttl_seconds=300,
        max_requests_per_minute=10,
        max_requests_per_session=25,
        max_tokens_per_session=400,  # Small token cap to test per-session model limit
    )

    async def _run():
        reg = build_default_phase1_registry()
        gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
        router = LLMRouter(use_mock=True, is_production=False)
        orch = AgentOrchestrator(
            llm_router=router,
            tool_registry=reg,
            tool_gateway=gw,
            audit_log=audit,
            access_guard=guard,
        )

        # 1. Direct call to orchestrator.run() without auth_token MUST raise AccessDeniedError
        with pytest.raises(AccessDeniedError):
            await orch.run(
                message="Hi, I'm Sarah from Crestview, $40k budget.",
                session_id="sess_direct",
                user_id="user_direct",
                auth_token=None,
            )

        # Authenticate legitimately in backend
        auth = guard.authenticate("BACKEND_SECRET_777", session_id="sess_direct", user_id="user_direct")

        async with ProjectMCPClient(
            db_path=str(db.db_path),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as mcp:
            gw.attach_mcp_client(mcp)

            paused = await orch.run(
                message="Hi, I'm Sarah Jenkins at Crestview Logistics, $40,000 budget, s.jenkins@crestview.com.",
                session_id="sess_direct",
                user_id="user_direct",
                run_id="run_guard_1",
                auth_token=auth.auth_token,
            )
            assert paused.status == "pending_approval"

            tokens = {
                req.tool_name: gw.approve_request(req.request_id, session_id="sess_direct", user_id="user_direct")
                for req in paused.pending_approvals
            }

            # 2. Direct call to resume_after_approval() without valid auth_token MUST raise AccessDeniedError
            with pytest.raises(AccessDeniedError):
                await orch.resume_after_approval(
                    run_id="run_guard_1",
                    approved_tokens=tokens,
                    auth_token="tampered_token",
                )
            # Paused run must still exist and ZERO contacts written to SQLite
            assert orch.has_paused_run("run_guard_1") is True
            with db.read_connection() as conn:
                assert conn.execute("SELECT COUNT(*) AS c FROM crm_contacts").fetchone()["c"] == 0

            # 3. Valid backend auth_token allows resume to succeed ONCE
            done = await orch.resume_after_approval(
                run_id="run_guard_1",
                approved_tokens=tokens,
                auth_token=auth.auth_token,
            )
            assert done.status == "completed"

            # 4. Subsequent run exceeds max_tokens_per_session (400) -> blocked with RateLimitExceededError
            with pytest.raises(RateLimitExceededError, match="Session model token limit reached"):
                await orch.run(
                    message="Another inquiry",
                    session_id="sess_direct",
                    user_id="user_direct",
                    auth_token=auth.auth_token,
                )

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 3. E2E on All 6 Diverse Inquiries from data/sample_leads.json (Local Mock + Real MCP + SQLite)
# ---------------------------------------------------------------------------

def test_e2e_all_6_diverse_sample_inquiries_with_mcp_and_sqlite(tmp_path):
    samples = streamlit_app.load_sample_leads()
    assert len(samples) >= 5

    db = SQLiteDatabase(tmp_path / "e2e_6_samples.db")
    mem = SQLiteMemoryStore(db)
    audit = AuditLogRepository(db)
    cost = CostTracker(db, budget_cap_usd=Decimal("0.05"))
    traces_dir = tmp_path / "traces"

    async def _run_all():
        reg = build_default_phase1_registry()
        gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
        router = LLMRouter(use_mock=True, is_production=False)
        orch = AgentOrchestrator(
            llm_router=router,
            tool_registry=reg,
            tool_gateway=gw,
            memory_store=mem,
            audit_log=audit,
            cost_tracker=cost,
            traces_dir=traces_dir,
        )
        completed_results = []
        async with ProjectMCPClient(
            db_path=str(db.db_path),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as mcp:
            gw.attach_mcp_client(mcp)
            for idx, sample in enumerate(samples, start=1):
                run_id = f"e2e_sample_{idx}"
                res = await orch.run(
                    message=sample["message"],
                    channel=sample.get("channel", "Website Contact Form"),
                    session_id="e2e_sess",
                    user_id="e2e_user",
                    run_id=run_id,
                )
                if res.status == "pending_approval":
                    tokens = {
                        req.tool_name: gw.approve_request(req.request_id, session_id="e2e_sess", user_id="e2e_user")
                        for req in res.pending_approvals
                    }
                    res = await orch.resume_after_approval(run_id=run_id, approved_tokens=tokens)

                assert res.status == "completed"
                assert res.termination_reason == TerminationReason.FINAL_ANSWER
                assert res.is_mock is True  # Explicitly marked Mock, separated from live Gemini
                bant = streamlit_app._extract_bant_from_result(res)
                assert bant is not None
                assert bant["intent_category"] == sample["category"]
                assert bant["priority"] == sample["expected_priority"]

                # Verify JSONL trace exists and matches run_id
                trace_events = JSONLTraceWriter.read_trace(traces_dir / f"{run_id}.jsonl")
                assert len(trace_events) >= 2
                assert all(e["run_id"] == run_id for e in trace_events)
                completed_results.append(res)
        return completed_results

    results = asyncio.run(_run_all())
    assert len(results) == 6
    # Verify real avg cost/task strictly excludes all 6 Mock runs
    assert cost.get_real_average_cost_per_task()["real_runs_count"] == 0


# ---------------------------------------------------------------------------
# 4. Local HTTP-Mock Verification of the Live explicit_failure (Human Denial) Scenario
# ---------------------------------------------------------------------------

def test_explicit_failure_human_denial_scenario_with_gemini_http_mock_and_audit_alignment(tmp_path):
    """
    Validates locally (via httpx.MockTransport — ZERO live API calls, writes only to tmp_path)
    the exact explicit_failure scenario designed for live Gemini execution:
    - Real GeminiProvider (is_mock=False) executes READ tools, then proposes WRITE tools.
    - Human explicitly denies WRITE operations via ToolExecutionGateway.
    - Agent completes cleanly with ZERO rows written to crm_contacts / crm_reply_drafts / crm_notes.
    - JSONL Trace and Audit Logs align 1-to-1 on lifecycle & tool events (including run_finished)
      while keeping numeric token counts visible and zero secrets leaked.
    """
    import httpx
    from app.key_manager import KeyManager
    from app.providers.gemini_provider import GeminiProvider

    db = SQLiteDatabase(tmp_path / "explicit_fail_sim.db")
    mem = SQLiteMemoryStore(db)
    audit = AuditLogRepository(db)
    cost = CostTracker(db, budget_cap_usd=Decimal("0.05"))
    traces_dir = tmp_path / "traces"

    turn = {"n": 0}

    def _gemini_mock_transport(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                status_code=200,
                json={
                    "candidates": [{
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {"name": "search_crm_contact", "args": {"email": "david@millerdental.com"}},
                                    "thoughtSignature": "sig_ef_1",
                                },
                                {
                                    "functionCall": {"name": "score_lead_bant", "args": {"message": "SMB dental clinic $4,500 budget"}},
                                    "thoughtSignature": "sig_ef_2",
                                },
                            ],
                        },
                        "finishReason": "STOP",
                    }],
                    "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 80, "totalTokenCount": 980},
                },
            )
        if turn["n"] == 2:
            return httpx.Response(
                status_code=200,
                json={
                    "candidates": [{
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "create_crm_contact",
                                        "args": {"name": "David Miller", "email": "david@millerdental.com", "priority": "Medium", "lead_score": 55},
                                    },
                                    "thoughtSignature": "sig_ef_3",
                                },
                                {
                                    "functionCall": {
                                        "name": "save_reply_draft",
                                        "args": {"recipient_email": "david@millerdental.com", "subject": "Follow-up", "draft_body": "Hi David..."},
                                    },
                                    "thoughtSignature": "sig_ef_4",
                                },
                            ],
                        },
                        "finishReason": "STOP",
                    }],
                    "usageMetadata": {"promptTokenCount": 1400, "candidatesTokenCount": 110, "totalTokenCount": 1510},
                },
            )
        return httpx.Response(
            status_code=200,
            json={
                "candidates": [{
                    "content": {
                        "role": "model",
                        "parts": [{"text": "Qualification complete. Both CRM write actions were explicitly denied by the user; no records were created."}],
                    },
                    "finishReason": "STOP",
                }],
                "usageMetadata": {"promptTokenCount": 1750, "candidatesTokenCount": 40, "totalTokenCount": 1790},
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_gemini_mock_transport)) as client:
            gem = GeminiProvider(
                key_manager=KeyManager(["AIzaSyTestExplicitFailKey"]),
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
                approved_gemini_model="gemini-3.5-flash-lite",
            )
            reg = build_default_phase1_registry()
            gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
            orch = AgentOrchestrator(
                llm_router=router,
                tool_registry=reg,
                tool_gateway=gw,
                memory_store=mem,
                audit_log=audit,
                cost_tracker=cost,
                traces_dir=traces_dir,
            )
            async with ProjectMCPClient(
                db_path=str(db.db_path),
                gateway_secret_hex=gw.gateway_secret_hex,
                approval_secret_hex=gw.approval_secret_hex,
            ) as mcp:
                gw.attach_mcp_client(mcp)
                paused = await orch.run(
                    message="Hi, I'm David Miller from Miller Dental Clinics. Budget $4,500, email david@millerdental.com.",
                    session_id="sess_ef",
                    user_id="reviewer_1",
                    run_id="explicit_failure_local_check",
                )
                assert paused.status == "pending_approval"
                denied = {}
                for req in paused.pending_approvals:
                    gw.deny_request(req.request_id, session_id="sess_ef", user_id="reviewer_1", reason="Human denied SMB write")
                    denied[req.tool_name] = "Human denied SMB write"
                return await orch.resume_after_approval(run_id="explicit_failure_local_check", denied_tools=denied)

    res = asyncio.run(_run())
    assert res.status == "completed"
    assert res.is_mock is False
    assert res.llm_calls_made == 3

    # Zero unauthorized CRM writes in SQLite
    with db.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM crm_contacts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM crm_reply_drafts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM crm_notes").fetchone()[0] == 0

    # Verify Trace & Audit Logs alignment + numeric tokens + zero secret leaks
    trace_events = JSONLTraceWriter.read_trace(traces_dir / "explicit_failure_local_check.jsonl")
    audit_events = audit.get_events_for_run("explicit_failure_local_check")
    assert all(e["is_mock"] is False for e in trace_events)
    assert [e["event_type"] for e in trace_events].count("llm_call") == 3
    assert [e["event_type"] for e in audit_events].count("approval_denied") == 2
    assert [(e["event_type"], e.get("status")) for e in trace_events if e["event_type"] == "run_finished"] == [
        ("run_finished", "pending_approval"),
        ("run_finished", "completed"),
    ]
    assert [(e["event_type"], e["status"]) for e in audit_events if e["event_type"] == "run_finished"] == [
        ("run_finished", "pending_approval"),
        ("run_finished", "completed"),
    ]
    first_llm = next(e for e in trace_events if e["event_type"] == "llm_call")
    assert first_llm["payload"]["usage"]["total_tokens"] == 980
    assert "AIzaSyTestExplicitFailKey" not in (traces_dir / "explicit_failure_local_check.jsonl").read_text(encoding="utf-8")
