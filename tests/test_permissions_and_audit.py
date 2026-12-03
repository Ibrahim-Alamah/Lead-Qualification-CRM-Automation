"""
Phase 3 AuditLog & JSONL TraceWriter Tests.
Verifies:
1. Durable SQLite AuditLog persistence across connection restart.
2. Strict secret/token/signature/nonce/jti redaction in both AuditLog and JSONL Traces.
3. Fail-closed behavior when a security-critical audit write fails.
4. Valid JSONL format, sequential ordering, run_id isolation, and write-error resilience.
"""

import json
import pytest

from app.governance.audit_log import AuditLogError, AuditLogRepository, sanitize_payload
from app.governance.trace_writer import JSONLTraceWriter
from app.storage.database import SQLiteDatabase


def test_audit_log_persists_across_restart_and_redacts_secrets(tmp_path):
    db_file = tmp_path / "audit_restart.db"
    db1 = SQLiteDatabase(db_file)
    audit1 = AuditLogRepository(db1)

    audit1.record_event(
        event_type="tool_executed",
        status="success",
        run_id="run_audit_1",
        session_id="sess_1",
        user_id="user_1",
        provider="gemini",
        is_mock=False,
        tool_name="create_crm_contact",
        args={
            "name": "Sarah Jenkins",
            "api_key": "AIzaSySuperSecretKey1234567890",
            "signature": "deadbeef1234567890",
            "nonce": "secret_nonce_abc",
            "jti": "jti_secret_xyz",
            "approval_token": "tok_secret_999",
            "note": "Contact with sk-secretOpenAIKey1234567890",
        },
        permission_decision="approved_by_human",
        tokens=150,
        cost_usd=0.0002,
    )
    del audit1, db1

    # Re-open SQLite DB after restart
    db2 = SQLiteDatabase(db_file)
    audit2 = AuditLogRepository(db2)
    events = audit2.get_events_for_run("run_audit_1")
    assert len(events) == 1

    raw_row_str = json.dumps(events[0])
    assert "AIzaSySuperSecretKey" not in raw_row_str
    assert "deadbeef1234567890" not in raw_row_str
    assert "secret_nonce_abc" not in raw_row_str
    assert "jti_secret_xyz" not in raw_row_str
    assert "tok_secret_999" not in raw_row_str
    assert "sk-secretOpenAIKey" not in raw_row_str
    assert "[REDACTED]" in raw_row_str
    assert "[REDACTED_SECRET]" in raw_row_str


def test_audit_log_critical_event_fails_closed_on_db_error(tmp_path):
    db = SQLiteDatabase(tmp_path / "audit_fail.db")
    audit = AuditLogRepository(db)

    # Drop audit_logs table to simulate storage failure
    with db.transaction() as conn:
        conn.execute("DROP TABLE audit_logs;")

    # Non-critical event does not crash
    assert audit.record_event(event_type="info_ping", status="ok", critical=False) == ""

    # Security-critical event MUST fail closed (raise AuditLogError)
    with pytest.raises(AuditLogError):
        audit.record_event(event_type="write_tool_authorized", status="authorized", critical=True)


def test_jsonl_trace_writer_ordering_isolation_redaction_and_error_resilience(tmp_path):
    traces_dir = tmp_path / "traces"
    writer_a = JSONLTraceWriter(traces_dir, run_id="run_A")
    writer_b = JSONLTraceWriter(traces_dir, run_id="run_B")

    writer_a.write_event(
        "run_started",
        {"message": "Hello", "app_access_code": "MY_SECRET_CODE", "api_key": "AIzaSyHiddenKey99999999999"},
        is_mock=False,
        status="started",
    )
    writer_b.write_event("run_started", {"message": "Other run"}, is_mock=True, status="started")
    writer_a.write_event(
        "tool_call",
        {"tool_name": "search_crm_contact", "gateway_approval_token": "tok_xyz", "signature": "sig_123"},
        is_mock=False,
        status="success",
    )

    # Runs must be strictly isolated in separate files
    events_a = JSONLTraceWriter.read_trace(writer_a.trace_path)
    events_b = JSONLTraceWriter.read_trace(writer_b.trace_path)
    assert len(events_a) == 2
    assert len(events_b) == 1
    assert [e["seq"] for e in events_a] == [1, 2]
    assert all(e["run_id"] == "run_A" for e in events_a)
    assert all(e["run_id"] == "run_B" for e in events_b)

    # Secrets must NEVER appear in the raw JSONL file
    raw_a = writer_a.trace_path.read_text(encoding="utf-8")
    assert "MY_SECRET_CODE" not in raw_a
    assert "AIzaSyHiddenKey" not in raw_a
    assert "tok_xyz" not in raw_a
    assert "sig_123" not in raw_a

    # Write error resilience: pointing trace_path to a directory causes OSError without corrupting previous file
    bad_writer = JSONLTraceWriter(traces_dir, run_id="run_bad")
    bad_dir = traces_dir / "unwritable_dir"
    bad_dir.mkdir()
    bad_writer.trace_path = bad_dir
    res = bad_writer.write_event("test_fail", {"x": 1})
    assert res is None
    assert bad_writer.write_errors == 1


def test_sanitize_payload_allows_exact_numeric_token_counts_and_redacts_secrets_and_invalid_types(tmp_path):
    payload = {
        "prompt_tokens": 1194,
        "completion_tokens": 204,
        "total_tokens": 1398,
        "max_output_tokens": 1024,
        "total_tokens_used": 1398,
        "total_prompt_tokens": 1194,
        "total_completion_tokens": 204,
        # Sensitive token/secret keys MUST stay redacted
        "auth_token": "sess_secret_xyz",
        "approval_token": "appr_secret_123",
        "GatewayApprovalToken": "gat_secret_456",
        "gateway_approval_token": {"jti": "jti_1", "signature": "sig_1"},
        "access_token": "acc_secret_789",
        "custom_token": "should_redact",
        "api_key": "AIzaSySecretKey1234567890",
        "thought_signature": "EjQKG2dlbWluaS1zaWc=",
    }
    cleaned = sanitize_payload(payload)
    assert cleaned["prompt_tokens"] == 1194
    assert cleaned["completion_tokens"] == 204
    assert cleaned["total_tokens"] == 1398
    assert cleaned["max_output_tokens"] == 1024
    assert cleaned["total_tokens_used"] == 1398
    assert cleaned["total_prompt_tokens"] == 1194
    assert cleaned["total_completion_tokens"] == 204

    for secret_key in (
        "auth_token",
        "approval_token",
        "GatewayApprovalToken",
        "gateway_approval_token",
        "access_token",
        "custom_token",
        "api_key",
        "thought_signature",
    ):
        assert cleaned[secret_key] == "[REDACTED]"

    # Reject booleans, strings, None, or dicts under allowed numeric token keys
    invalid_types = sanitize_payload({
        "prompt_tokens": True,
        "completion_tokens": False,
        "total_tokens": "1398",
        "max_output_tokens": "AIzaSyLeakedSecret123456",
        "total_tokens_used": None,
        "total_prompt_tokens": {"nested": 10},
        "total_completion_tokens": [10],
    })
    for k in invalid_types:
        assert invalid_types[k] == "[REDACTED]"

    # Verify JSONLTraceWriter persists numeric token counts while redacting secrets
    writer = JSONLTraceWriter(tmp_path / "traces", run_id="run_tok_check")
    writer.write_event("llm_call", payload, is_mock=False, status="ok")
    events = JSONLTraceWriter.read_trace(writer.trace_path)
    assert events[0]["payload"]["prompt_tokens"] == 1194
    assert events[0]["payload"]["total_tokens"] == 1398
    assert events[0]["payload"]["auth_token"] == "[REDACTED]"
    assert events[0]["payload"]["approval_token"] == "[REDACTED]"


def test_trace_and_audit_log_alignment_and_intentional_separation_across_pause_and_resume(tmp_path):
    """
    Verifies:
    1. Lifecycle & tool events match 1-to-1 between Trace and Audit Logs across pause & resume,
       including the final run_finished(completed) event after resume_after_approval().
    2. Intentional separation is preserved:
       - llm_call events are recorded in JSONL Trace only (NOT duplicated into audit_logs).
       - approval_granted / approval_denied decisions are recorded in audit_logs by ToolExecutionGateway.
    """
    import asyncio
    from app.agent.orchestrator import AgentOrchestrator
    from app.agent.tool_gateway import ToolExecutionGateway
    from app.agent.tool_registry import build_default_phase1_registry
    from app.llm_router import LLMRouter
    from app.schemas import PermissionPolicy

    db = SQLiteDatabase(tmp_path / "trace_audit_align.db")
    audit = AuditLogRepository(db)
    traces_dir = tmp_path / "traces"

    async def _run():
        reg = build_default_phase1_registry()
        gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, audit_log=audit)
        router = LLMRouter(use_mock=True, is_production=False)
        orch = AgentOrchestrator(
            llm_router=router,
            tool_registry=reg,
            tool_gateway=gw,
            audit_log=audit,
            traces_dir=traces_dir,
        )
        paused = await orch.run(
            message="Hi, I'm Sarah Jenkins at Crestview Logistics. Budget $40,000, s.jenkins@crestview.com.",
            session_id="sess_align",
            user_id="user_align",
            run_id="run_align_1",
        )
        assert paused.status == "pending_approval"
        tokens = {
            req.tool_name: gw.approve_request(req.request_id, session_id="sess_align", user_id="user_align")
            for req in paused.pending_approvals
        }
        done = await orch.resume_after_approval(run_id="run_align_1", approved_tokens=tokens)
        assert done.status == "completed"
        return done

    done = asyncio.run(_run())
    trace_events = JSONLTraceWriter.read_trace(traces_dir / "run_align_1.jsonl")
    audit_events = audit.get_events_for_run("run_align_1")

    trace_types = [e["event_type"] for e in trace_events]
    audit_types = [e["event_type"] for e in audit_events]

    # 1. Final run_finished(completed) MUST exist in BOTH Trace AND Audit Logs
    trace_finished = [(e["event_type"], e.get("status")) for e in trace_events if e["event_type"] == "run_finished"]
    audit_finished = [(e["event_type"], e["status"]) for e in audit_events if e["event_type"] == "run_finished"]
    assert trace_finished == [("run_finished", "pending_approval"), ("run_finished", "completed")]
    assert audit_finished == [("run_finished", "pending_approval"), ("run_finished", "completed")]

    # 2. All 3 LLM turns (including the resumed turn) appear in Trace as llm_call, and NEVER in audit_logs
    assert trace_types.count("llm_call") == done.llm_calls_made == 3
    assert "llm_call" not in audit_types

    # 3. Approval decisions appear in audit_logs (not duplicated as fake Trace events)
    assert audit_types.count("approval_granted") == 2
    assert "approval_granted" not in trace_types

    # 4. Tool execution events match 1-to-1 between Trace and Audit Logs
    assert trace_types.count("tool_call") == audit_types.count("tool_executed")
    assert trace_types.count("tool_call_resumed") == audit_types.count("tool_executed_after_approval")
