"""
Lead Qualification & CRM Automation Autonomous AI Agent — Streamlit UI (Sole Capstone Interface).

Connected directly to the real backend components:
- CapstoneAccessGuard (backend APP_ACCESS_CODE verification, non-forgeable session auth, Rate Limiting)
- AgentOrchestrator (Single Agent Loop + Tool Calling + stateful mid-run Pause/Resume)
- ToolExecutionGateway (ask_on_write + GatewayCallProof + GatewayApprovalToken)
- ProjectMCPClient <-> mcp_server/crm_mcp_server.py (real MCP stdio protocol)
- SQLiteDatabase (Logical Domains: Agent Memory | CRM Data | Audit Logs)
- CostTracker (Reserve -> Execute -> Settle under $0.05 USD cap) & JSONLTraceWriter
- Bilingual Presentation Layer (app/ui/i18n.py): Arabic (default, RTL) / English (LTR)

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
from app.ui.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_LABELS,
    SUPPORTED_LANGUAGES,
    get_direction,
    get_direction_css,
    ltr_isolate,
    normalize_language,
    t,
    translate_channel,
    translate_error_message,
    translate_intent,
    translate_priority,
    translate_status,
    translate_termination,
)

SAMPLES_PATH = PROJECT_ROOT / "data" / "sample_leads.json"
CANONICAL_CHANNELS = ["Website Contact Form", "Email", "Chatbot", "LinkedIn", "Contact Form"]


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
    if "ui_lang" not in st.session_state:
        st.session_state["ui_lang"] = DEFAULT_LANGUAGE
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
    if "canonical_exec_mode" not in st.session_state:
        st.session_state["canonical_exec_mode"] = "gemini" if settings.is_production else "mock"
    if "canonical_sample_idx" not in st.session_state:
        st.session_state["canonical_sample_idx"] = 0
    if "_last_applied_sample_idx" not in st.session_state:
        st.session_state["_last_applied_sample_idx"] = 0


def _render_language_switcher() -> str:
    """Render persistent top-level Arabic/English switcher and apply full RTL/LTR CSS."""
    lang_col, _ = st.columns([2, 6])
    with lang_col:
        selected = st.radio(
            t("language_label", st.session_state.get("ui_lang", DEFAULT_LANGUAGE)),
            options=list(SUPPORTED_LANGUAGES),
            format_func=lambda code: LANGUAGE_LABELS.get(code, code),
            key="ui_lang",
            horizontal=True,
        )
    lang = normalize_language(selected)
    st.markdown(get_direction_css(lang), unsafe_allow_html=True)
    return lang


def _render_access_gate(access_guard: CapstoneAccessGuard, lang: str) -> bool:
    """Enforce backend APP_ACCESS_CODE verification when configured or in production."""
    if not access_guard.is_access_code_configured and not settings.is_production:
        st.sidebar.info(t("local_dev_access_info", lang))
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
            t(
                "authorized_session_badge",
                lang,
                requests_made=usage["requests_made"],
                max_requests=usage["max_requests_per_session"],
            )
        )
        if st.sidebar.button(t("btn_lock_signout", lang)):
            access_guard.revoke_session(st.session_state["session_id"])
            st.session_state["auth_token"] = None
            st.rerun()
        return True
    except AccessDeniedError:
        pass

    st.title(t("app_title_gate", lang))
    st.warning(t("access_restricted_warning", lang))
    with st.form("access_gate_form"):
        code_input = st.text_input(t("access_code_input_label", lang), type="password")
        submitted = st.form_submit_button(t("btn_unlock_agent", lang))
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
                st.error(translate_error_message(str(exc), lang))

    st.caption(t("access_gate_caption", lang))
    return False


def main() -> None:
    st.set_page_config(
        page_title=t("page_title", DEFAULT_LANGUAGE),
        page_icon="🤖",
        layout="wide",
    )
    _init_session_state()
    lang = _render_language_switcher()

    services = get_backend_services()
    access_guard: CapstoneAccessGuard = services["access_guard"]
    memory_store: SQLiteMemoryStore = services["memory_store"]
    crm_adapter: SQLiteMockCRMAdapter = services["crm_adapter"]
    audit_log: AuditLogRepository = services["audit_log"]
    cost_tracker: CostTracker = services["cost_tracker"]
    db: SQLiteDatabase = services["db"]

    if not _render_access_gate(access_guard, lang):
        return

    # --- Sidebar: Runtime Mode, Budget Cap & Governance Status ---
    st.sidebar.header(t("sidebar_header", lang))
    mode_keys = ["gemini"] if settings.is_production else ["mock", "gemini"]
    if st.session_state["canonical_exec_mode"] not in mode_keys:
        st.session_state["canonical_exec_mode"] = mode_keys[0]
    mode_widget_key = f"exec_mode_widget_{lang}"

    def _sync_exec_mode() -> None:
        st.session_state["canonical_exec_mode"] = st.session_state[mode_widget_key]

    st.sidebar.radio(
        t("execution_mode_label", lang),
        options=mode_keys,
        index=mode_keys.index(st.session_state["canonical_exec_mode"]),
        format_func=lambda m: t("mode_mock_label", lang) if m == "mock" else t("mode_gemini_label", lang),
        key=mode_widget_key,
        on_change=_sync_exec_mode,
    )
    use_mock = st.session_state["canonical_exec_mode"] == "mock"

    if use_mock:
        st.sidebar.warning(t("mode_mock_warning", lang))
    else:
        model_display = settings.GEMINI_MODEL or t("model_not_configured", lang)
        st.sidebar.info(t("mode_gemini_info", lang, model=model_display))
        if not settings.GEMINI_MODEL_APPROVED:
            st.sidebar.error(t("model_unapproved_error", lang))

    st.sidebar.markdown(
        f"- **{t('gov_domain_label', lang)}:** `Customer service`\n"
        f"- **{t('gov_permission_label', lang)}:** `{settings.AGENT_PERMISSION_POLICY}`\n"
        f"- **{t('gov_max_turns_label', lang)}:** `{settings.AGENT_MAX_TURNS}`\n"
        f"- **{t('gov_budget_cap_label', lang)}:** `${settings.AGENT_BUDGET_CAP_USD:.2f} USD` ({t('gov_budget_cap_unit', lang)})\n"
        f"- **{t('gov_openai_fallback_label', lang)}:** {t('gov_openai_fallback_val', lang)}"
    )

    st.title(t("app_title_main", lang))
    st.caption(t("app_subtitle", lang))

    # --- Input Section + Sample Presets ---
    samples = load_sample_leads()
    if samples:
        sample_indices = list(range(len(samples) + 1))
        if st.session_state["canonical_sample_idx"] not in sample_indices:
            st.session_state["canonical_sample_idx"] = 0

        def _format_sample(idx: int) -> str:
            if idx == 0:
                return t("sample_placeholder", lang)
            s = samples[idx - 1]
            return f"{s['title']} — {translate_intent(s['category'], lang)}"

        sample_widget_key = f"sample_widget_{lang}"

        def _sync_sample_idx() -> None:
            st.session_state["canonical_sample_idx"] = st.session_state[sample_widget_key]

        st.selectbox(
            t("sample_select_label", lang),
            options=sample_indices,
            index=sample_indices.index(st.session_state["canonical_sample_idx"]),
            format_func=_format_sample,
            key=sample_widget_key,
            on_change=_sync_sample_idx,
        )
        chosen_idx = st.session_state["canonical_sample_idx"]
        if chosen_idx != st.session_state["_last_applied_sample_idx"]:
            st.session_state["_last_applied_sample_idx"] = chosen_idx
            if chosen_idx > 0:
                st.session_state["inquiry_text"] = samples[chosen_idx - 1]["message"]
                sample_ch = samples[chosen_idx - 1].get("channel", "Website Contact Form")
                st.session_state["inquiry_channel"] = (
                    sample_ch if sample_ch in CANONICAL_CHANNELS else "Website Contact Form"
                )

    col_in, col_ch = st.columns([3, 1])
    with col_in:
        inquiry_msg = st.text_area(
            t("inquiry_textarea_label", lang),
            value=st.session_state["inquiry_text"],
            height=140,
            placeholder=t("inquiry_textarea_placeholder", lang),
        )
        st.session_state["inquiry_text"] = inquiry_msg
    with col_ch:
        if st.session_state["inquiry_channel"] not in CANONICAL_CHANNELS:
            st.session_state["inquiry_channel"] = CANONICAL_CHANNELS[0]
        channel_widget_key = f"channel_widget_{lang}"

        def _sync_channel() -> None:
            st.session_state["inquiry_channel"] = st.session_state[channel_widget_key]

        st.selectbox(
            t("channel_label", lang),
            options=CANONICAL_CHANNELS,
            index=CANONICAL_CHANNELS.index(st.session_state["inquiry_channel"]),
            format_func=lambda ch: translate_channel(ch, lang),
            key=channel_widget_key,
            on_change=_sync_channel,
        )
        channel = st.session_state["inquiry_channel"]
        run_clicked = st.button(t("btn_run_agent", lang), type="primary", use_container_width=True)

    # --- Execute Agent Run ---
    if run_clicked:
        if not inquiry_msg or len(inquiry_msg.strip()) < 5:
            st.error(t("err_inquiry_too_short", lang))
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
                with st.spinner(t("spinner_running_agent", lang)):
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
                st.error(t("err_access_blocked", lang, error=translate_error_message(str(exc), lang)))
            except ProviderError as exc:
                st.error(t("err_provider_failed", lang, error=str(exc)))
            except Exception as exc:
                st.error(t("err_agent_failed", lang, exc_type=type(exc).__name__, error=str(exc)))

    # --- Pending Human Approval Panel (Stateful Resume without Repeating Prior Steps) ---
    paused_ctx = st.session_state.get("paused_context")
    last_res: Optional[AgentRunResult] = st.session_state.get("last_result")

    if paused_ctx and last_res and last_res.status == "pending_approval" and last_res.pending_approvals:
        st.divider()
        st.subheader(t("approval_subheader", lang))
        st.info(t("approval_info", lang))

        decisions: Dict[str, str] = {}
        decision_options = ["Approve", "Deny"]
        for req in last_res.pending_approvals:
            canonical_dec_key = f"canonical_dec_{req.request_id}"
            if canonical_dec_key not in st.session_state or st.session_state[canonical_dec_key] not in decision_options:
                st.session_state[canonical_dec_key] = "Approve"
            dec_widget_key = f"dec_widget_{req.request_id}_{lang}"

            def _sync_decision(c_key: str = canonical_dec_key, w_key: str = dec_widget_key) -> None:
                st.session_state[c_key] = st.session_state[w_key]

            with st.expander(
                t("approval_expander_title", lang, tool_name=req.tool_name, request_id=req.request_id),
                expanded=True,
            ):
                st.json(req.arguments)
                st.radio(
                    t("approval_decision_label", lang, tool_name=req.tool_name),
                    options=decision_options,
                    index=decision_options.index(st.session_state[canonical_dec_key]),
                    format_func=lambda v: t("btn_approve", lang) if v == "Approve" else t("btn_deny", lang),
                    key=dec_widget_key,
                    on_change=_sync_decision,
                    horizontal=True,
                )
                decisions[req.request_id] = st.session_state[canonical_dec_key]

        if st.button(t("btn_submit_decisions", lang), type="primary"):
            # Re-verify backend authorization at the exact moment of write approval
            if access_guard.is_access_code_configured or settings.is_production:
                try:
                    access_guard.require_write_approval_authorized(
                        auth_token=st.session_state.get("auth_token"),
                        session_id=st.session_state["session_id"],
                        user_id=st.session_state["user_id"],
                    )
                except AccessDeniedError as exc:
                    st.error(t("err_write_approval_rejected", lang, error=translate_error_message(str(exc), lang)))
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

            with st.spinner(t("spinner_resuming_agent", lang)):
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
        mode_badge = (
            t("badge_mock", lang)
            if last_res.is_mock
            else t("badge_gemini", lang, model=last_res.model_used or settings.GEMINI_MODEL)
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(t("metric_run_status", lang), translate_status(last_res.status, lang))
        c2.metric(t("metric_termination", lang), translate_termination(last_res.termination_reason.value, lang))
        c3.metric(t("metric_turns_calls", lang), ltr_isolate(f"{last_res.turns_executed} / {last_res.llm_calls_made}"))
        c4.metric(t("metric_exec_mode", lang), mode_badge)

        if last_res.error:
            st.error(t("err_stop_reason", lang, error=last_res.error))

        tab_res, tab_steps, tab_mem, tab_cost, tab_audit = st.tabs(
            [
                t("tab_qualification", lang),
                t("tab_steps", lang),
                t("tab_memory_crm", lang),
                t("tab_cost", lang),
                t("tab_audit", lang),
            ]
        )

        with tab_res:
            if last_res.final_answer:
                st.subheader(t("sec_final_answer", lang))
                st.write(last_res.final_answer)

            bant = _extract_bant_from_result(last_res)
            if bant:
                st.subheader(t("sec_bant_details", lang))
                b1, b2, b3 = st.columns(3)
                b1.metric(t("metric_lead_score", lang), ltr_isolate(f"{bant.get('lead_score', 0)} / 100"))
                b2.metric(t("metric_priority", lang), translate_priority(bant.get("priority", ""), lang))
                b3.metric(t("metric_intent", lang), translate_intent(bant.get("intent_category", ""), lang))
                st.json(bant)

            draft = _extract_saved_draft_from_result(last_res)
            if draft:
                st.subheader(t("sec_saved_draft", lang))
                st.text_input(t("field_draft_subject", lang), value=draft.get("subject", ""), disabled=True)
                st.text_area(t("field_draft_body", lang), value=draft.get("draft_body", ""), height=160, disabled=True)

        with tab_steps:
            st.subheader(t("sec_agent_steps", lang, run_id=last_res.run_id))
            for step in last_res.steps:
                with st.expander(
                    t(
                        "step_expander_title",
                        lang,
                        turn=step.turn,
                        provider=step.provider,
                        model=step.model,
                        tools_count=len(step.tool_calls),
                    ),
                    expanded=True,
                ):
                    if step.llm_content:
                        st.markdown(f"{t('step_thought_label', lang)} {step.llm_content}")
                    text_dir = get_direction(lang)
                    text_align = "right" if text_dir == "rtl" else "left"
                    arrow = "←" if text_dir == "rtl" else "→"
                    tool_word = "الأداة" if lang == "ar" else "Tool"
                    status_word = "الحالة" if lang == "ar" else "Status"
                    for tc, tr in zip(step.tool_calls, step.tool_results):
                        status_txt = translate_status(tr.status, lang)
                        st.markdown(
                            f"<div dir='{text_dir}' style='text-align:{text_align}; margin:0.35rem 0;'>"
                            f"• <strong>{tool_word}</strong> <code class='ltr-tech'>{tc.name}</code> "
                            f"{arrow} {status_word}: <code>{status_txt}</code>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                        st.json({"arguments": tc.arguments, "output": tr.output, "error": tr.error})

        with tab_mem:
            st.subheader(t("sec_memory_crm", lang))
            search_q = st.text_input(t("search_memory_crm_label", lang), value="")
            if search_q.strip():
                st.markdown(t("search_memory_matches", lang))
                st.json(memory_store.search_leads(search_q.strip()))
                st.markdown(t("search_crm_matches", lang))
                st.json(crm_adapter.search_contact(email=search_q.strip(), company=search_q.strip()))
            else:
                st.caption(t("search_empty_caption", lang))

        with tab_cost:
            st.subheader(t("sec_cost_tracker", lang))
            cost_summary = cost_tracker.get_run_cost_summary(last_res.run_id)
            avg_real = cost_tracker.get_real_average_cost_per_task()
            m1, m2, m3, m4 = st.columns(4)
            m1.metric(t("metric_actual_cost", lang), ltr_isolate(f"${cost_summary['known_spent_usd']}"))
            m2.metric(t("metric_remaining_budget", lang), ltr_isolate(f"${cost_summary['remaining_usd']}"))
            in_tok = cost_summary.get("total_prompt_tokens", 0) or 0
            out_tok = cost_summary.get("total_completion_tokens", 0) or 0
            m3.metric(t("metric_total_tokens", lang), ltr_isolate(f"{in_tok + out_tok} ({in_tok} / {out_tok})"))
            avg_val = avg_real.get("avg_cost_per_task_usd")
            m4.metric(
                t("metric_real_avg_cost", lang),
                ltr_isolate(f"${avg_val}") if avg_val is not None else t("not_available", lang),
            )
            with st.expander(t("cost_raw_details_label", lang), expanded=True):
                st.json({"current_run": cost_summary, "real_non_mock_average": avg_real})

        with tab_audit:
            st.subheader(t("sec_audit_logs", lang))
            run_events = audit_log.get_events_for_run(last_res.run_id)
            st.caption(t("audit_events_count", lang, run_id=last_res.run_id, count=len(run_events)))
            st.json(run_events)

    st.divider()
    st.caption(t("footer_render_notice", lang))


if __name__ == "__main__":
    main()
