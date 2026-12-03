"""
Lead Qualification & CRM Automation Autonomous AI Agent — Streamlit UI (Sole Capstone Interface).

Connected directly to the real backend components:
- CapstoneAccessGuard (backend APP_ACCESS_CODE verification, non-forgeable session auth, Rate Limiting)
- AgentOrchestrator (Single Agent Loop + Tool Calling + stateful mid-run Pause/Resume)
- ToolExecutionGateway (ask_on_write + GatewayCallProof + GatewayApprovalToken)
- ProjectMCPClient <-> mcp_server/crm_mcp_server.py (real MCP stdio protocol)
- SQLiteDatabase (Logical Domains: Agent Memory | CRM Data | Audit Logs)
- CostTracker (Reserve -> Execute -> Settle under $0.05 USD cap) & JSONLTraceWriter

NOTE ON RENDER FREE & DEMO SECURITY:
- Render Free uses an ephemeral filesystem; SQLite data and in-memory rate-limit/session
  counters may reset upon restart or redeploy. SQLite restart persistence is verified locally.
- APP_ACCESS_CODE protection is designed for this Capstone demo and is NOT a replacement
  for a full production IAM / OAuth / RBAC system.
"""

import asyncio
import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

import streamlit as st

from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import ToolExecutionGateway
from app.agent.tool_registry import build_default_phase1_registry
from app.config import PROJECT_ROOT, settings
from app.crm.sqlite_mock_adapter import SQLiteMockCRMAdapter
from app.governance.access_guard import (
    AccessDeniedError,
    CapstoneAccessGuard,
    RateLimitExceededError,
)
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import CostTracker
from app.llm_router import LLMRouter
from app.mcp_client import ProjectMCPClient
from app.providers.base import ProviderError
from app.schemas import AgentRunResult, PermissionPolicy
from app.storage.database import SQLiteDatabase
from app.storage.memory_store import SQLiteMemoryStore

SAMPLES_PATH = PROJECT_ROOT / "data" / "sample_leads.json"


def _run_async(coro):
    """Run an async coroutine cleanly inside Streamlit's synchronous execution model."""
    return asyncio.run(coro)


@st.cache_resource
def get_backend_services() -> Dict[str, Any]:
    """Initialize shared backend singletons (SQLite, Memory, CRM, Audit, CostTracker, AccessGuard)."""
    db = SQLiteDatabase(settings.SQLITE_DB_PATH)
    memory_store = SQLiteMemoryStore(db)
    crm_adapter = SQLiteMockCRMAdapter(db)
    audit_log = AuditLogRepository(db)
    cost_tracker = CostTracker(db, budget_cap_usd=Decimal(str(settings.AGENT_BUDGET_CAP_USD)))
    access_guard = CapstoneAccessGuard(
        session_ttl_seconds=3600,
        max_requests_per_minute=10,
        max_requests_per_session=25,
    )
    return {
        "db": db,
        "memory_store": memory_store,
        "crm_adapter": crm_adapter,
        "audit_log": audit_log,
        "cost_tracker": cost_tracker,
        "access_guard": access_guard,
    }


def load_sample_leads() -> List[Dict[str, Any]]:
    if not SAMPLES_PATH.exists():
        return []
    with open(SAMPLES_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _extract_bant_from_result(result: AgentRunResult) -> Optional[Dict[str, Any]]:
    for step in result.steps:
        for tr in step.tool_results:
            if tr.tool_name == "score_lead_bant" and tr.status == "success":
                return tr.output
    return None


def _extract_saved_draft_from_result(result: AgentRunResult) -> Optional[Dict[str, Any]]:
    for step in result.steps:
        for tr in step.tool_results:
            if tr.tool_name == "save_reply_draft" and tr.status == "success":
                return tr.output.get("draft")
    return None


async def _execute_agent_run_with_mcp(
    orchestrator: AgentOrchestrator,
    gateway: ToolExecutionGateway,
    db_path: str,
    message: str,
    channel: str,
    session_id: str,
    user_id: str,
    auth_token: Optional[str] = None,
) -> AgentRunResult:
    async with ProjectMCPClient(
        db_path=db_path,
        gateway_secret_hex=gateway.gateway_secret_hex,
        approval_secret_hex=gateway.approval_secret_hex,
    ) as mcp_client:
        gateway.attach_mcp_client(mcp_client)
        return await orchestrator.run(
            message=message,
            channel=channel,
            session_id=session_id,
            user_id=user_id,
            auth_token=auth_token,
        )


async def _resume_agent_run_with_mcp(
    orchestrator: AgentOrchestrator,
    gateway: ToolExecutionGateway,
    db_path: str,
    run_id: str,
    approved_tokens: Dict[str, Any],
    denied_tools: Dict[str, str],
    auth_token: Optional[str] = None,
) -> AgentRunResult:
    async with ProjectMCPClient(
        db_path=db_path,
        gateway_secret_hex=gateway.gateway_secret_hex,
        approval_secret_hex=gateway.approval_secret_hex,
    ) as mcp_client:
        gateway.attach_mcp_client(mcp_client)
        return await orchestrator.resume_after_approval(
            run_id=run_id,
            approved_tokens=approved_tokens,
            denied_tools=denied_tools,
            auth_token=auth_token,
        )


def _init_session_state() -> None:
    if "session_id" not in st.session_state:
        st.session_state["session_id"] = f"st_{uuid.uuid4().hex[:12]}"
    if "user_id" not in st.session_state:
        st.session_state["user_id"] = "capstone_reviewer"
    if "auth_token" not in st.session_state:
        st.session_state["auth_token"] = None
    if "last_result" not in st.session_state:
        st.session_state["last_result"] = None
    if "paused_context" not in st.session_state:
        st.session_state["paused_context"] = None
    if "inquiry_text" not in st.session_state:
        st.session_state["inquiry_text"] = ""
    if "inquiry_channel" not in st.session_state:
        st.session_state["inquiry_channel"] = "Website Contact Form"


def _render_access_gate(access_guard: CapstoneAccessGuard) -> bool:
    """Enforce backend APP_ACCESS_CODE verification when configured or in production."""
    if not access_guard.is_access_code_configured and not settings.is_production:
        st.sidebar.info(
            "Local Dev Mode: APP_ACCESS_CODE is unset. Set APP_ACCESS_CODE in Render/env to enforce the demo access gate."
        )
        return True

    # Verify existing backend session token
    try:
        access_guard.require_authorized(
            st.session_state.get("auth_token"),
            st.session_state["session_id"],
            user_id=st.session_state["user_id"],
        )
        usage = access_guard.get_session_usage(st.session_state["session_id"])
        st.sidebar.success(
            f"Authorized Session ({usage['requests_made']}/{usage['max_requests_per_session']} requests)"
        )
        if st.sidebar.button("Lock / Sign Out"):
            access_guard.revoke_session(st.session_state["session_id"])
            st.session_state["auth_token"] = None
            st.rerun()
        return True
    except AccessDeniedError:
        pass

    st.title("Lead Qualification & CRM Autonomous AI Agent")
    st.warning("Access Restricted — Enter the Demo Access Code to unlock the Capstone Agent.")
    with st.form("access_gate_form"):
        code_input = st.text_input("Demo Access Code", type="password")
        submitted = st.form_submit_button("Unlock Agent")
        if submitted:
            try:
                auth_session = access_guard.authenticate(
                    submitted_code=code_input,
                    session_id=st.session_state["session_id"],
                    user_id=st.session_state["user_id"],
                )
                st.session_state["auth_token"] = auth_session.auth_token
                st.rerun()
            except AccessDeniedError as exc:
                st.error(str(exc))

    st.caption(
        "Capstone Demo Guard: APP_ACCESS_CODE is verified strictly in the backend over HTTPS and never exposed to the browser. "
        "Not a replacement for production IAM/OAuth/RBAC."
    )
    return False


def main() -> None:
    st.set_page_config(
        page_title="Customer Service & Lead Qualification AI Agent",
        page_icon="🤖",
        layout="wide",
    )
    _init_session_state()
    services = get_backend_services()
    access_guard: CapstoneAccessGuard = services["access_guard"]
    memory_store: SQLiteMemoryStore = services["memory_store"]
    crm_adapter: SQLiteMockCRMAdapter = services["crm_adapter"]
    audit_log: AuditLogRepository = services["audit_log"]
    cost_tracker: CostTracker = services["cost_tracker"]
    db: SQLiteDatabase = services["db"]

    if not _render_access_gate(access_guard):
        return

    # --- Sidebar: Runtime Mode, Budget Cap & Governance Status ---
    st.sidebar.header("Agent Governance & Controls")
    mode_options = ["Gemini Live"] if settings.is_production else ["Local Mock (Test Only)", "Gemini Live"]
    selected_mode = st.sidebar.radio("Execution Mode", mode_options)
    use_mock = selected_mode == "Local Mock (Test Only)"

    if use_mock:
        st.sidebar.warning("Mode: MOCK (Local testing only — excluded from real avg cost/task)")
    else:
        st.sidebar.info(f"Mode: GEMINI LIVE (Model: {settings.GEMINI_MODEL or 'Not configured'})")
        if not settings.GEMINI_MODEL_APPROVED:
            st.sidebar.error("GEMINI_MODEL_APPROVED=False — Live execution will fail closed until approved.")

    st.sidebar.markdown(
        f"- **Domain:** `Customer service`\n"
        f"- **Permission Policy:** `{settings.AGENT_PERMISSION_POLICY}`\n"
        f"- **Max Turns:** `{settings.AGENT_MAX_TURNS}`\n"
        f"- **Budget Cap:** `${settings.AGENT_BUDGET_CAP_USD:.2f} USD/task`\n"
        f"- **OpenAI Live Fallback:** `NOT VERIFIED` (Disabled)"
    )

    st.title("Autonomous Customer Service & Lead Qualification Agent")
    st.caption(
        "Single Agent Loop + Real MCP Server + SQLite Memory + ask_on_write Permissions + CostTracker ($0.05 cap)"
    )

    # --- Input Section + Sample Presets ---
    samples = load_sample_leads()
    if samples:
        preset_titles = ["-- Select a sample lead --"] + [f"{s['title']} ({s['category']})" for s in samples]
        chosen = st.selectbox("Quick Test Samples (`data/sample_leads.json`)", preset_titles)
        if chosen != "-- Select a sample lead --":
            idx = preset_titles.index(chosen) - 1
            st.session_state["inquiry_text"] = samples[idx]["message"]
            st.session_state["inquiry_channel"] = samples[idx].get("channel", "Website Contact Form")

    col_in, col_ch = st.columns([3, 1])
    with col_in:
        inquiry_msg = st.text_area(
            "Inbound Customer Inquiry",
            value=st.session_state["inquiry_text"],
            height=140,
            placeholder="Paste an inbound customer email, contact form message, or chat inquiry...",
        )
    with col_ch:
        channel = st.selectbox(
            "Channel",
            ["Website Contact Form", "Email", "Chatbot", "LinkedIn", "Contact Form"],
            index=0,
        )
        run_clicked = st.button("Run Autonomous Agent", type="primary", use_container_width=True)

    # --- Execute Agent Run ---
    if run_clicked:
        if not inquiry_msg or len(inquiry_msg.strip()) < 5:
            st.error("Please enter a customer inquiry (at least 5 characters).")
        else:
            enforced_guard = (
                access_guard if (access_guard.is_access_code_configured or settings.is_production) else None
            )
            try:
                router = LLMRouter(
                    use_mock=use_mock,
                    is_production=settings.is_production,
                    enable_openai_fallback=False,
                )
                registry = build_default_phase1_registry()
                gateway = ToolExecutionGateway(
                    tool_registry=registry,
                    policy=PermissionPolicy(settings.AGENT_PERMISSION_POLICY),
                    audit_log=audit_log,
                )
                orchestrator = AgentOrchestrator(
                    llm_router=router,
                    tool_registry=registry,
                    tool_gateway=gateway,
                    memory_store=memory_store,
                    audit_log=audit_log,
                    cost_tracker=cost_tracker,
                    access_guard=enforced_guard,
                    traces_dir=None if use_mock else settings.TRACES_DIR,
                )
                with st.spinner("Running Agent Loop via MCP Server..."):
                    res = _run_async(
                        _execute_agent_run_with_mcp(
                            orchestrator=orchestrator,
                            gateway=gateway,
                            db_path=str(db.db_path),
                            message=inquiry_msg.strip(),
                            channel=channel,
                            session_id=st.session_state["session_id"],
                            user_id=st.session_state["user_id"],
                            auth_token=st.session_state.get("auth_token"),
                        )
                    )
                st.session_state["last_result"] = res
                if res.status == "pending_approval":
                    st.session_state["paused_context"] = {
                        "run_id": res.run_id,
                        "orchestrator": orchestrator,
                        "gateway": gateway,
                    }
                else:
                    st.session_state["paused_context"] = None
            except (AccessDeniedError, RateLimitExceededError) as exc:
                st.error(f"Request blocked by Capstone Demo Guard: {exc}")
            except ProviderError as exc:
                st.error(f"Controlled Provider Failure (No silent fallback to Mock): {exc}")
            except Exception as exc:
                st.error(f"Agent execution failed ({type(exc).__name__}): {exc}")

    # --- Pending Human Approval Panel (Stateful Resume without Repeating Prior Steps) ---
    paused_ctx = st.session_state.get("paused_context")
    last_res: Optional[AgentRunResult] = st.session_state.get("last_result")

    if paused_ctx and last_res and last_res.status == "pending_approval" and last_res.pending_approvals:
        st.divider()
        st.subheader("Human Approval Required (`ask_on_write`)")
        st.info(
            "The agent paused before executing WRITE tools. Review each action below and Approve or Deny. "
            "Resuming continues from the paused step without repeating prior READ calls."
        )

        decisions: Dict[str, str] = {}
        for req in last_res.pending_approvals:
            with st.expander(f"WRITE Tool: `{req.tool_name}` (Request ID: `{req.request_id}`)", expanded=True):
                st.json(req.arguments)
                decisions[req.request_id] = st.radio(
                    f"Decision for `{req.tool_name}`",
                    ["Approve", "Deny"],
                    key=f"dec_{req.request_id}",
                    horizontal=True,
                )

        if st.button("Submit Human Decisions & Resume Agent", type="primary"):
            # Re-verify backend authorization at the exact moment of write approval
            if access_guard.is_access_code_configured or settings.is_production:
                try:
                    access_guard.require_write_approval_authorized(
                        auth_token=st.session_state.get("auth_token"),
                        session_id=st.session_state["session_id"],
                        user_id=st.session_state["user_id"],
                    )
                except AccessDeniedError as exc:
                    st.error(f"Write approval rejected by backend: {exc}")
                    st.stop()

            gw: ToolExecutionGateway = paused_ctx["gateway"]
            orch: AgentOrchestrator = paused_ctx["orchestrator"]
            approved_tokens = {}
            denied_tools = {}

            for req in last_res.pending_approvals:
                if decisions.get(req.request_id) == "Approve":
                    token = gw.approve_request(
                        req.request_id,
                        session_id=st.session_state["session_id"],
                        user_id=st.session_state["user_id"],
                    )
                    approved_tokens[req.tool_name] = token
                else:
                    gw.deny_request(
                        req.request_id,
                        session_id=st.session_state["session_id"],
                        user_id=st.session_state["user_id"],
                        reason="Denied by human reviewer in Streamlit UI.",
                    )
                    denied_tools[req.tool_name] = "Denied by human reviewer in Streamlit UI."

            with st.spinner("Resuming agent from paused state via MCP Server..."):
                resumed = _run_async(
                    _resume_agent_run_with_mcp(
                        orchestrator=orch,
                        gateway=gw,
                        db_path=str(db.db_path),
                        run_id=paused_ctx["run_id"],
                        approved_tokens=approved_tokens,
                        denied_tools=denied_tools,
                        auth_token=st.session_state.get("auth_token"),
                    )
                )
            st.session_state["last_result"] = resumed
            st.session_state["paused_context"] = None
            st.rerun()

    # --- Results & Observability Panels ---
    if last_res:
        st.divider()
        mode_badge = "MOCK (Local Test)" if last_res.is_mock else f"GEMINI LIVE ({last_res.model_used})"
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Run Status", last_res.status.upper())
        c2.metric("Termination", last_res.termination_reason.value)
        c3.metric("Turns / LLM Calls", f"{last_res.turns_executed} / {last_res.llm_calls_made}")
        c4.metric("Execution Mode", mode_badge)

        if last_res.error:
            st.error(f"Error / Stop Reason: {last_res.error}")

        tab_res, tab_steps, tab_mem, tab_cost, tab_audit = st.tabs(
            ["Qualification & Draft", "Agent Steps & MCP Tools", "SQLite Memory & CRM", "Cost Tracker", "Audit Logs"]
        )

        with tab_res:
            if last_res.final_answer:
                st.subheader("Final Agent Answer")
                st.write(last_res.final_answer)

            bant = _extract_bant_from_result(last_res)
            if bant:
                st.subheader("BANT Qualification & Extracted Details")
                b1, b2, b3 = st.columns(3)
                b1.metric("Lead Score", f"{bant.get('lead_score', 0)} / 100")
                b2.metric("Priority", bant.get("priority", "N/A"))
                b3.metric("Intent", bant.get("intent_category", "N/A"))
                st.json(bant)

            draft = _extract_saved_draft_from_result(last_res)
            if draft:
                st.subheader("Saved Reply Draft (Never Sent Automatically)")
                st.text_input("Subject", value=draft.get("subject", ""), disabled=True)
                st.text_area("Draft Body", value=draft.get("draft_body", ""), height=160, disabled=True)

        with tab_steps:
            st.subheader(f"Agent Loop Execution Steps (`run_id`: `{last_res.run_id}`)")
            for step in last_res.steps:
                with st.expander(
                    f"Turn {step.turn} — {step.provider} ({step.model}) | Tools: {len(step.tool_calls)}",
                    expanded=True,
                ):
                    if step.llm_content:
                        st.markdown(f"**Agent Thought/Content:** {step.llm_content}")
                    for tc, tr in zip(step.tool_calls, step.tool_results):
                        st.markdown(f"- **Tool `{tc.name}`** -> Status: `{tr.status}`")
                        st.json({"arguments": tc.arguments, "output": tr.output, "error": tr.error})

        with tab_mem:
            st.subheader("SQLite Persistent Agent Memory & CRM Records")
            search_q = st.text_input("Search Memory / CRM by email or company", value="")
            if search_q.strip():
                st.markdown("**Agent Memory Matches:**")
                st.json(memory_store.search_leads(search_q.strip()))
                st.markdown("**CRM Contact Matches:**")
                st.json(crm_adapter.search_contact(email=search_q.strip(), company=search_q.strip()))
            else:
                st.caption("Enter an email, name, or company above to inspect live SQLite Memory and CRM Data.")

        with tab_cost:
            st.subheader("Cost Tracker & Budget Cap (`$0.05 USD`)")
            cost_summary = cost_tracker.get_run_cost_summary(last_res.run_id)
            avg_real = cost_tracker.get_real_average_cost_per_task()
            st.json({"current_run": cost_summary, "real_non_mock_average": avg_real})

        with tab_audit:
            st.subheader("Persistent SQLite Audit Logs")
            run_events = audit_log.get_events_for_run(last_res.run_id)
            st.json(run_events)

    st.divider()
    st.caption(
        "Render Free Notice: Render Free uses an ephemeral filesystem — SQLite data and in-memory rate-limit/session "
        "counters reset on restart/redeploy. SQLite restart persistence is verified locally. "
        "APP_ACCESS_CODE is a Capstone demo guard, not a production IAM/OAuth/RBAC system."
    )


if __name__ == "__main__":
    main()
