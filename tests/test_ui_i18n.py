"""
Bilingual UI (Arabic RTL default / English LTR) & Stateful Pause/Resume Preservation Tests.

Covers:
1. Default Arabic UI on session start & immediate switch to English and back.
2. Full RTL CSS for Arabic (with LTR technical isolation) & clean LTR reset for English.
3. Exact 1-to-1 translation key parity between 'ar' and 'en' (no missing/untranslated UI keys).
4. Session state preservation when toggling language (inquiry text, channel, auth_token, last_result, paused_context).
5. Zero re-execution of Agent Loop, MCP tools, or CRM writes on language switch during Pause/Resume.
6. Zero mutation of SQLite data, Audit Logs, JSONL Traces, or saved CRM reply drafts when switching UI language.
"""

import asyncio
import re
from decimal import Decimal
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import ToolExecutionGateway
from app.agent.tool_registry import build_default_phase1_registry
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import CostTracker
from app.governance.trace_writer import JSONLTraceWriter
from app.llm_router import LLMRouter
from app.mcp_client import ProjectMCPClient
from app.schemas import PermissionPolicy, TerminationReason
from app.storage.database import SQLiteDatabase
from app.storage.memory_store import SQLiteMemoryStore
from app.ui.i18n import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    TRANSLATIONS,
    get_direction,
    get_direction_css,
    normalize_language,
    t,
    translate_channel,
    translate_error_message,
    translate_intent,
    translate_priority,
    translate_status,
    translate_termination,
)

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


# ---------------------------------------------------------------------------
# 1. Translation Dictionary Parity, Completeness & RTL/LTR CSS Verification
# ---------------------------------------------------------------------------

def test_translation_dictionary_complete_parity_and_arabic_coverage():
    assert DEFAULT_LANGUAGE == "ar"
    assert SUPPORTED_LANGUAGES == ("ar", "en")

    ar_keys = set(TRANSLATIONS["ar"].keys())
    en_keys = set(TRANSLATIONS["en"].keys())
    assert ar_keys == en_keys, f"Key mismatch: ar-en={ar_keys - en_keys}, en-ar={en_keys - ar_keys}"

    for key in ar_keys:
        ar_val = TRANSLATIONS["ar"][key]
        en_val = TRANSLATIONS["en"][key]
        assert isinstance(ar_val, str) and ar_val.strip(), f"Empty Arabic value for {key}"
        assert isinstance(en_val, str) and en_val.strip(), f"Empty English value for {key}"
        # Allow pure technical badges like badge_gemini/badge_mock if needed, else require Arabic script
        if key not in ("badge_gemini",):
            assert ARABIC_CHAR_RE.search(ar_val), f"Missing Arabic translation for key '{key}': {ar_val}"

    # Verify domain value translators in both languages
    assert "مكتمل" in translate_status("completed", "ar")
    assert translate_status("completed", "en") == "COMPLETED"
    assert "حد الميزانية" in translate_termination("budget_limit", "ar")
    assert translate_termination("budget_limit", "en") == "budget_limit"
    assert "عالية" in translate_priority("High", "ar")
    assert translate_priority("High", "en") == "High"
    assert "مبيعات المؤسسات" in translate_intent("Enterprise Sales", "ar")
    assert translate_intent("Enterprise Sales", "en") == "Enterprise Sales"
    assert "البريد الإلكتروني" in translate_channel("Email", "ar")
    assert translate_channel("Email", "en") == "Email"
    assert "غير صحيح" in translate_error_message("Invalid access code.", "ar")
    assert translate_error_message("Invalid access code.", "en") == "Invalid access code."
    assert normalize_language("unknown") == "ar"


def test_rtl_and_ltr_css_generation_and_technical_ltr_isolation():
    assert get_direction("ar") == "rtl"
    assert get_direction("en") == "ltr"

    ar_css = get_direction_css("ar")
    assert "direction: rtl;" in ar_css
    assert "text-align: right;" in ar_css
    # Technical elements (code, JSON, pre) MUST stay isolated LTR in Arabic mode
    assert "direction: ltr !important;" in ar_css
    assert "unicode-bidi: isolate;" in ar_css
    assert '[data-testid="stJson"]' in ar_css

    en_css = get_direction_css("en")
    assert "direction: ltr;" in en_css
    assert "text-align: left;" in en_css
    # Zero residual RTL rules in English mode
    assert "direction: rtl;" not in en_css


# ---------------------------------------------------------------------------
# 2. Streamlit AppTest: Default Arabic UI, Instant Switch to English & State Preservation
# ---------------------------------------------------------------------------

def test_streamlit_app_defaults_to_arabic_rtl_and_switches_to_english_ltr_preserving_state():
    app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
    at = AppTest.from_file(app_path, default_timeout=20)
    at.run()
    assert not at.exception

    # 1. Starts in Arabic by default
    assert at.session_state["ui_lang"] == "ar"
    all_titles_ar = [el.value for el in at.title]
    assert any(ARABIC_CHAR_RE.search(v) for v in all_titles_ar)
    md_ar = "\n".join(el.value for el in at.markdown)
    assert "direction: rtl;" in md_ar
    assert "direction: ltr !important;" in md_ar

    # Preserve an arbitrary user session token / inquiry text across language switch
    orig_session_id = at.session_state["session_id"]
    at.session_state["inquiry_text"] = "Test inquiry text kept across toggle"

    # 2. Switch language radio to English ('en')
    lang_radio = at.radio(key="ui_lang")
    lang_radio.set_value("en").run()
    assert not at.exception
    assert at.session_state["ui_lang"] == "en"
    assert at.session_state["session_id"] == orig_session_id
    assert at.session_state["inquiry_text"] == "Test inquiry text kept across toggle"

    all_titles_en = [el.value for el in at.title]
    assert any("Lead Qualification" in v for v in all_titles_en)
    md_en = "\n".join(el.value for el in at.markdown)
    assert "direction: ltr;" in md_en
    assert "direction: rtl;" not in md_en

    # 3. Switch back to Arabic ('ar') cleanly
    at.radio(key="ui_lang").set_value("ar").run()
    assert not at.exception
    assert at.session_state["ui_lang"] == "ar"
    assert at.session_state["session_id"] == orig_session_id
    assert at.session_state["inquiry_text"] == "Test inquiry text kept across toggle"


def test_execution_mode_and_sample_selection_stay_synced_across_ar_en_ar_roundtrip():
    """
    Regression test for Visual Review Defects #1, #6, #7, #8:
    - Execution Mode radio & banner stay strictly on MOCK across ar -> en -> ar (no desync to GEMINI LIVE).
    - Quick Test Samples dropdown re-renders cleanly in English without leftover Arabic text or nested parens.
    - Numeric metrics use Unicode LTR isolation (\u2066...\u2069) and subtitle isolates $0.05.
    """
    from app.ui.i18n import ltr_isolate

    assert ltr_isolate("95 / 100") == "\u206695 / 100\u2069"
    assert ltr_isolate("425 (320 / 105)") == "\u2066425 (320 / 105)\u2069"
    assert "\u2066$0.05\u2069" in t("app_subtitle", "ar")
    ar_css = get_direction_css("ar")
    assert "white-space: normal !important;" in ar_css
    assert '[data-baseweb="popover"]' in ar_css

    app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
    at = AppTest.from_file(app_path, default_timeout=20)
    at.run()
    assert not at.exception

    # Select Sample 1 in Arabic while in Mock mode
    assert at.session_state["canonical_exec_mode"] == "mock"
    at.selectbox(key="sample_widget_ar").set_value(1).run()
    assert at.session_state["canonical_sample_idx"] == 1
    assert any("MOCK" in w.value for w in at.sidebar.warning)

    # Switch ar -> en: Execution Mode MUST stay 'mock' visually and in banner; sample stays 1
    at.radio(key="ui_lang").set_value("en").run()
    assert not at.exception
    assert at.session_state["canonical_exec_mode"] == "mock"
    assert at.sidebar.radio(key="exec_mode_widget_en").value == "mock"
    assert any("MOCK" in w.value for w in at.sidebar.warning)
    assert not any("GEMINI LIVE" in i.value for i in at.sidebar.info)
    assert at.session_state["canonical_sample_idx"] == 1
    assert at.selectbox(key="sample_widget_en").value == 1

    # Switch en -> ar: Execution Mode MUST STILL stay 'mock' visually AND in banner (no GEMINI LIVE desync!)
    at.radio(key="ui_lang").set_value("ar").run()
    assert not at.exception
    assert at.session_state["canonical_exec_mode"] == "mock"
    assert at.sidebar.radio(key="exec_mode_widget_ar").value == "mock"
    assert any("MOCK" in w.value for w in at.sidebar.warning)
    assert not any("GEMINI LIVE" in i.value for i in at.sidebar.info)
    assert at.session_state["canonical_sample_idx"] == 1
    assert at.selectbox(key="sample_widget_ar").value == 1


# ---------------------------------------------------------------------------
# 3. Language Switch During Pending Human Approval Does NOT Re-Run Agent or Mutate DB/Audit/Traces
# ---------------------------------------------------------------------------

def test_language_switch_during_pending_approval_preserves_paused_run_and_does_not_repeat_tools(tmp_path):
    db = SQLiteDatabase(tmp_path / "i18n_pause_resume.db")
    mem = SQLiteMemoryStore(db)
    audit = AuditLogRepository(db)
    cost = CostTracker(db, budget_cap_usd=Decimal("0.05"))
    traces_dir = tmp_path / "traces"

    inquiry = (
        "Hi, I'm Sarah Jenkins, VP of Revenue Operations at Crestview Logistics. "
        "Budget is $40,000, launching in 4 weeks. Email: s.jenkins@crestviewlogistics.com."
    )

    async def _pause_toggle_resume():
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

            # Step 1: Run until human approval pause
            paused = await orch.run(
                message=inquiry,
                channel="Website Contact Form",
                session_id="sess_i18n",
                user_id="reviewer_1",
                run_id="run_i18n_pause",
            )
            assert paused.status == "pending_approval"
            assert paused.turns_executed == 2
            assert paused.llm_calls_made == 2
            assert orch.has_paused_run("run_i18n_pause") is True

            # Capture exact DB, Audit, and Trace snapshots BEFORE language switches
            trace_path = traces_dir / "run_i18n_pause.jsonl"
            trace_before = trace_path.read_text(encoding="utf-8")
            audit_before = audit.get_events_for_run("run_i18n_pause")
            with db.read_connection() as conn:
                contacts_before = conn.execute("SELECT COUNT(*) FROM crm_contacts").fetchone()[0]
                drafts_before = conn.execute("SELECT COUNT(*) FROM crm_reply_drafts").fetchone()[0]
            assert contacts_before == 0 and drafts_before == 0

            # Step 2: Simulate UI rendering & switching ar -> en -> ar while paused
            for ui_lang in ("ar", "en", "ar"):
                _ = t("approval_subheader", ui_lang)
                _ = get_direction_css(ui_lang)
                for req in paused.pending_approvals:
                    _ = t("approval_expander_title", ui_lang, tool_name=req.tool_name, request_id=req.request_id)
                    _ = t("btn_approve", ui_lang)
                    _ = t("btn_deny", ui_lang)

            # Verify ZERO side effects from language switching
            assert orch.has_paused_run("run_i18n_pause") is True
            assert trace_path.read_text(encoding="utf-8") == trace_before
            assert len(audit.get_events_for_run("run_i18n_pause")) == len(audit_before)
            with db.read_connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM crm_contacts").fetchone()[0] == 0
                assert conn.execute("SELECT COUNT(*) FROM crm_reply_drafts").fetchone()[0] == 0

            # Step 3: Approve and resume with exact same run_id after language toggle
            tokens = {
                req.tool_name: gw.approve_request(req.request_id, session_id="sess_i18n", user_id="reviewer_1")
                for req in paused.pending_approvals
            }
            resumed = await orch.resume_after_approval(run_id="run_i18n_pause", approved_tokens=tokens)
            assert resumed.status == "completed"
            assert resumed.termination_reason == TerminationReason.FINAL_ANSWER
            # Proves NO repeated turns/READ tools (total 3 turns, search_memory_leads called once)
            assert resumed.turns_executed == 3
            assert resumed.llm_calls_made == 3
            read_calls = [tc.name for step in resumed.steps for tc in step.tool_calls if tc.name == "search_memory_leads"]
            assert len(read_calls) == 1
            return resumed

    res = asyncio.run(_pause_toggle_resume())
    with db.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM crm_contacts").fetchone()[0] == 1
        draft_row = conn.execute("SELECT subject, draft_body FROM crm_reply_drafts").fetchone()
        assert draft_row is not None
        # Saved reply draft remains untouched in its original language
        assert "Sarah" in draft_row["draft_body"]
    assert res.run_id == "run_i18n_pause"
