"""
Centralized Bilingual Localization (Arabic RTL default / English LTR) for Streamlit UI.

Design guarantees:
- Pure presentation layer: NEVER mutates backend state, SQLite data, Audit Logs, JSONL Traces,
  MCP tool arguments, or CRM reply drafts.
- Exact 1-to-1 key parity between 'ar' and 'en'.
- Full RTL layout CSS for Arabic and clean LTR reset CSS for English, while isolating technical
  LTR tokens (emails, URLs, run_ids, tool names, JSON blocks, decimal costs, and code spans).
"""

from typing import Dict, Tuple

SUPPORTED_LANGUAGES: Tuple[str, str] = ("ar", "en")
DEFAULT_LANGUAGE: str = "ar"

LANGUAGE_LABELS: Dict[str, str] = {
    "ar": "العربية",
    "en": "English",
}

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "ar": {
        # Page & Language Switcher
        "page_title": "وكيل الذكاء الاصطناعي لخدمة العملاء وتأهيل العملاء المحتملين",
        "language_label": "اللغة / Language",
        "app_title_gate": "وكيل الذكاء الاصطناعي المستقل لتأهيل العملاء وإدارة CRM",
        "app_title_main": "وكيل الذكاء الاصطناعي المستقل لخدمة العملاء وتأهيل العملاء المحتملين",
        "app_subtitle": (
            "حلقة وكيل واحد (Single Agent Loop) + خادم MCP حقيقي + ذاكرة SQLite + "
            "صلاحيات ask_on_write + متتبع التكلفة CostTracker (سقف \u2066$0.05\u2069)"
        ),
        # Access Gate & Session
        "local_dev_access_info": (
            "وضع التطوير المحلي: متغير APP_ACCESS_CODE غير مضبوط. "
            "اضبط APP_ACCESS_CODE في Render أو البيئة لتفعيل بوابة الوصول التجريبية."
        ),
        "authorized_session_badge": "جلسة مصرح لها ({requests_made}/{max_requests} طلب)",
        "btn_lock_signout": "قفل الجلسة / تسجيل الخروج",
        "access_restricted_warning": "الوصول مقيّد — أدخل رمز الوصول التجريبي لفتح وكيل Capstone.",
        "access_code_input_label": "رمز الوصول التجريبي (Demo Access Code)",
        "btn_unlock_agent": "فتح الوكيل",
        "access_gate_caption": (
            "حماية النسخة التجريبية (Capstone Demo Guard): يتم التحقق من APP_ACCESS_CODE حصراً في الخلفية "
            "عبر HTTPS ولا يُكشف للمتصفح مطلقاً. لا يُعد بديلاً عن نظام مصادقة إنتاجي متكامل (IAM/OAuth/RBAC)."
        ),
        # Sidebar Governance & Controls
        "sidebar_header": "الحوكمة والتحكم في الوكيل",
        "execution_mode_label": "وضع التشغيل",
        "mode_mock_label": "محاكاة محلية (للاختبار فقط)",
        "mode_gemini_label": "Gemini الحي (الإنتاج)",
        "mode_mock_warning": "الوضع الحالي: MOCK (للاختبار المحلي فقط — مستبعد من متوسط التكلفة الحقيقية)",
        "mode_gemini_info": "الوضع الحالي: GEMINI LIVE (النموذج: {model})",
        "model_not_configured": "غير مضبوط",
        "model_unapproved_error": "`GEMINI_MODEL_APPROVED=False` — سيتوقف التشغيل الحي مغلقاً حتى يتم الاعتماد.",
        "gov_domain_label": "المجال",
        "gov_permission_label": "سياسة الصلاحيات",
        "gov_max_turns_label": "الحد الأقصى للجولات",
        "gov_budget_cap_label": "سقف الميزانية",
        "gov_budget_cap_unit": "لكل مهمة",
        "gov_openai_fallback_label": "بديل OpenAI الحي",
        "gov_openai_fallback_val": "`NOT VERIFIED` (معطّل)",
        # Input & Sample Presets
        "sample_select_label": "عينات اختبار سريعة (`data/sample_leads.json`)",
        "sample_placeholder": "-- اختر عينة استفسار عميل --",
        "inquiry_textarea_label": "استفسار العميل الوارد",
        "inquiry_textarea_placeholder": "الصق رسالة بريد إلكتروني واردة من عميل، أو نموذج تواصل، أو استفسار محادثة...",
        "channel_label": "قناة التواصل",
        "btn_run_agent": "تشغيل الوكيل المستقل",
        "err_inquiry_too_short": "يرجى إدخال استفسار عميل لا يقل عن 5 أحرف.",
        "spinner_running_agent": "جارٍ تشغيل حلقة الوكيل عبر خادم MCP...",
        "err_access_blocked": "تم حظر الطلب بواسطة حماية النسخة التجريبية: {error}",
        "err_provider_failed": "فشل منضبط في مزود النموذج (لا يوجد تحويل صامت إلى Mock): {error}",
        "err_agent_failed": "فشل تنفيذ الوكيل ({exc_type}): {error}",
        # Human Approval Panel (Pause / Resume)
        "approval_subheader": "موافقة بشرية مطلوبة (`ask_on_write`)",
        "approval_info": (
            "توقف الوكيل مؤقتاً قبل تنفيذ أدوات الكتابة (WRITE). راجع كل إجراء أدناه واختر الموافقة أو الرفض. "
            "يستأنف التشغيل من نقطة التوقف دون إعادة تنفيذ أدوات القراءة السابقة."
        ),
        "approval_expander_title": "أداة كتابة: `{tool_name}` (معرّف الطلب: `{request_id}`)",
        "approval_decision_label": "القرار للأداة `{tool_name}`",
        "btn_approve": "موافقة (Approve)",
        "btn_deny": "رفض (Deny)",
        "btn_submit_decisions": "اعتماد القرارات البشرية واستئناف الوكيل",
        "err_write_approval_rejected": "رفضت الخلفية اعتماد الكتابة: {error}",
        "spinner_resuming_agent": "جارٍ استئناف الوكيل من نقطة التوقف عبر خادم MCP...",
        # Summary Metrics & Badges
        "badge_mock": "MOCK (اختبار محلي)",
        "badge_gemini": "GEMINI LIVE ({model})",
        "metric_run_status": "حالة التشغيل",
        "metric_termination": "سبب الإنهاء",
        "metric_turns_calls": "الجولات / استدعاءات LLM",
        "metric_exec_mode": "وضع التنفيذ",
        "err_stop_reason": "سبب الخطأ أو التوقف: {error}",
        # Tabs
        "tab_qualification": "التأهيل ومسودة الرد",
        "tab_steps": "خطوات الوكيل وأدوات MCP",
        "tab_memory_crm": "ذاكرة SQLite وبيانات CRM",
        "tab_cost": "متتبع التكلفة والميزانية",
        "tab_audit": "سجلات التدقيق (Audit Logs)",
        # Tab 1: Qualification & Draft
        "sec_final_answer": "الإجابة النهائية للوكيل",
        "sec_bant_details": "تحليل التأهيل (BANT) والبيانات المستخرجة",
        "metric_lead_score": "درجة العميل المحتمل",
        "metric_priority": "الأولوية",
        "metric_intent": "فئة النية",
        "sec_saved_draft": "مسودة الرد المحفوظة (لا تُرسل تلقائياً أبداً)",
        "field_draft_subject": "عنوان الرسالة",
        "field_draft_body": "نص مسودة الرد",
        "not_available": "غير متاح",
        # Tab 2: Agent Steps & MCP Tools
        "sec_agent_steps": "خطوات تنفيذ حلقة الوكيل (`run_id`: `{run_id}`)",
        "step_expander_title": "الجولة {turn} — {provider} ({model}) | عدد الأدوات: {tools_count}",
        "step_thought_label": "**تحليل / محتوى الوكيل:**",
        "step_tool_item": "- **الأداة `{tool_name}`** ← الحالة: `{status}`",
        # Tab 3: SQLite Memory & CRM
        "sec_memory_crm": "ذاكرة الوكيل الدائمة وسجلات CRM في SQLite",
        "search_memory_crm_label": "ابحث في الذاكرة وCRM بالبريد الإلكتروني أو الاسم أو الشركة",
        "search_memory_matches": "**نتائج ذاكرة الوكيل (Agent Memory):**",
        "search_crm_matches": "**نتائج جهات الاتصال في CRM:**",
        "search_empty_caption": "أدخل بريداً إلكترونياً أو اسماً أو شركة أعلاه لاستعراض بيانات SQLite الفعلية للذاكرة وCRM.",
        # Tab 4: Cost Tracker
        "sec_cost_tracker": "متتبع التكلفة وسقف الميزانية (`$0.05 USD`)",
        "metric_actual_cost": "التكلفة الفعلية للتشغيل",
        "metric_remaining_budget": "الرصيد المتبقي من السقف",
        "metric_total_tokens": "إجمالي Tokens (إدخال / إخراج)",
        "metric_real_avg_cost": "متوسط التكلفة الحقيقية / مهمة",
        "cost_raw_details_label": "التفاصيل الخام لمتتبع التكلفة (JSON)",
        # Tab 5: Audit Logs
        "sec_audit_logs": "سجلات التدقيق الدائمة في SQLite (Audit Logs)",
        "audit_events_count": "عدد أحداث التدقيق المسجّلة لهذا التشغيل (`{run_id}`): **{count}**",
        # Footer
        "footer_render_notice": (
            "تنبيه Render Free: تستخدم خطة Render Free نظام ملفات مؤقت (Ephemeral) — "
            "تُعاد تهيئة بيانات SQLite وتُصفَّر عدادات تقييد المعدل وجلسات التفويض عند إعادة التشغيل أو إعادة النشر. "
            "تم التحقق من استمرارية SQLite بعد إعادة التشغيل محلياً فقط. "
            "رمز APP_ACCESS_CODE مخصص لحماية النسخة التجريبية لـ Capstone وليس بديلاً عن نظام مصادقة إنتاجي متكامل (IAM/OAuth/RBAC)."
        ),
        # Statuses (concise for metric cards — no ellipsis clipping)
        "status_completed": "مكتمل",
        "status_pending_approval": "بانتظار الموافقة",
        "status_blocked": "محظور أمنياً",
        "status_stopped": "متوقف",
        "status_failed": "فشل",
        "status_success": "نجح",
        "status_denied": "مرفوض",
        "status_error": "خطأ",
        # Termination reasons (concise for metric cards)
        "term_final_answer": "إجابة نهائية",
        "term_pending_approval": "بانتظار الموافقة",
        "term_budget_limit": "حد الميزانية",
        "term_usage_limit": "حد الاستخدام",
        "term_max_turns": "الحد الأقصى للجولات",
        "term_provider_error": "خطأ المزود",
        "term_security_blocked": "حظر أمني",
        "term_explicit_failure": "فشل صريح",
        # Priorities
        "prio_High": "عالية",
        "prio_Medium": "متوسطة",
        "prio_Low": "منخفضة",
        # Intent Categories (concise — avoids metric clipping & nested parens in dropdown)
        "intent_Enterprise Sales": "مبيعات المؤسسات",
        "intent_SMB Sales": "مبيعات الشركات الصغيرة",
        "intent_Partnership": "شراكة استراتيجية",
        "intent_Technical Support": "دعم فني",
        "intent_Vendor / Job Solicitation": "عرض مورد / توظيف",
        "intent_Spam / Irrelevant": "بريد مزعج",
        # Channels
        "channel_Website Contact Form": "نموذج تواصل الموقع (Website Contact Form)",
        "channel_Email": "البريد الإلكتروني (Email)",
        "channel_Chatbot": "المحادثة الآلية (Chatbot)",
        "channel_LinkedIn": "لينكدإن (LinkedIn)",
        "channel_Contact Form": "نموذج التواصل (Contact Form)",
        # Known AccessGuard error translations
        "err_invalid_access_code": "رمز الوصول غير صحيح.",
        "err_access_code_not_configured": "رمز الوصول غير مضبوط في الخلفية.",
        "err_session_expired": "انتهت صلاحية الجلسة؛ يرجى إعادة إدخال رمز الوصول.",
        "err_session_unauthorized": "الجلسة غير مصرح لها؛ يرجى التحقق من رمز الوصول.",
    },
    "en": {
        # Page & Language Switcher
        "page_title": "Customer Service & Lead Qualification AI Agent",
        "language_label": "Language / اللغة",
        "app_title_gate": "Lead Qualification & CRM Autonomous AI Agent",
        "app_title_main": "Autonomous Customer Service & Lead Qualification Agent",
        "app_subtitle": (
            "Single Agent Loop + Real MCP Server + SQLite Memory + "
            "ask_on_write Permissions + CostTracker ($0.05 cap)"
        ),
        # Access Gate & Session
        "local_dev_access_info": (
            "Local Dev Mode: APP_ACCESS_CODE is unset. Set APP_ACCESS_CODE in Render/env to enforce the demo access gate."
        ),
        "authorized_session_badge": "Authorized Session ({requests_made}/{max_requests} requests)",
        "btn_lock_signout": "Lock / Sign Out",
        "access_restricted_warning": "Access Restricted — Enter the Demo Access Code to unlock the Capstone Agent.",
        "access_code_input_label": "Demo Access Code",
        "btn_unlock_agent": "Unlock Agent",
        "access_gate_caption": (
            "Capstone Demo Guard: APP_ACCESS_CODE is verified strictly in the backend over HTTPS and never exposed to the browser. "
            "Not a replacement for production IAM/OAuth/RBAC."
        ),
        # Sidebar Governance & Controls
        "sidebar_header": "Agent Governance & Controls",
        "execution_mode_label": "Execution Mode",
        "mode_mock_label": "Local Mock (Test Only)",
        "mode_gemini_label": "Gemini Live",
        "mode_mock_warning": "Mode: MOCK (Local testing only — excluded from real avg cost/task)",
        "mode_gemini_info": "Mode: GEMINI LIVE (Model: {model})",
        "model_not_configured": "Not configured",
        "model_unapproved_error": "GEMINI_MODEL_APPROVED=False — Live execution will fail closed until approved.",
        "gov_domain_label": "Domain",
        "gov_permission_label": "Permission Policy",
        "gov_max_turns_label": "Max Turns",
        "gov_budget_cap_label": "Budget Cap",
        "gov_budget_cap_unit": "per task",
        "gov_openai_fallback_label": "OpenAI Live Fallback",
        "gov_openai_fallback_val": "`NOT VERIFIED` (Disabled)",
        # Input & Sample Presets
        "sample_select_label": "Quick Test Samples (`data/sample_leads.json`)",
        "sample_placeholder": "-- Select a sample lead --",
        "inquiry_textarea_label": "Inbound Customer Inquiry",
        "inquiry_textarea_placeholder": "Paste an inbound customer email, contact form message, or chat inquiry...",
        "channel_label": "Channel",
        "btn_run_agent": "Run Autonomous Agent",
        "err_inquiry_too_short": "Please enter a customer inquiry (at least 5 characters).",
        "spinner_running_agent": "Running Agent Loop via MCP Server...",
        "err_access_blocked": "Request blocked by Capstone Demo Guard: {error}",
        "err_provider_failed": "Controlled Provider Failure (No silent fallback to Mock): {error}",
        "err_agent_failed": "Agent execution failed ({exc_type}): {error}",
        # Human Approval Panel (Pause / Resume)
        "approval_subheader": "Human Approval Required (`ask_on_write`)",
        "approval_info": (
            "The agent paused before executing WRITE tools. Review each action below and Approve or Deny. "
            "Resuming continues from the paused step without repeating prior READ calls."
        ),
        "approval_expander_title": "WRITE Tool: `{tool_name}` (Request ID: `{request_id}`)",
        "approval_decision_label": "Decision for `{tool_name}`",
        "btn_approve": "Approve",
        "btn_deny": "Deny",
        "btn_submit_decisions": "Submit Human Decisions & Resume Agent",
        "err_write_approval_rejected": "Write approval rejected by backend: {error}",
        "spinner_resuming_agent": "Resuming agent from paused state via MCP Server...",
        # Summary Metrics & Badges
        "badge_mock": "MOCK (Local Test)",
        "badge_gemini": "GEMINI LIVE ({model})",
        "metric_run_status": "Run Status",
        "metric_termination": "Termination",
        "metric_turns_calls": "Turns / LLM Calls",
        "metric_exec_mode": "Execution Mode",
        "err_stop_reason": "Error / Stop Reason: {error}",
        # Tabs
        "tab_qualification": "Qualification & Draft",
        "tab_steps": "Agent Steps & MCP Tools",
        "tab_memory_crm": "SQLite Memory & CRM",
        "tab_cost": "Cost Tracker",
        "tab_audit": "Audit Logs",
        # Tab 1: Qualification & Draft
        "sec_final_answer": "Final Agent Answer",
        "sec_bant_details": "BANT Qualification & Extracted Details",
        "metric_lead_score": "Lead Score",
        "metric_priority": "Priority",
        "metric_intent": "Intent",
        "sec_saved_draft": "Saved Reply Draft (Never Sent Automatically)",
        "field_draft_subject": "Subject",
        "field_draft_body": "Draft Body",
        "not_available": "N/A",
        # Tab 2: Agent Steps & MCP Tools
        "sec_agent_steps": "Agent Loop Execution Steps (`run_id`: `{run_id}`)",
        "step_expander_title": "Turn {turn} — {provider} ({model}) | Tools: {tools_count}",
        "step_thought_label": "**Agent Thought/Content:**",
        "step_tool_item": "- **Tool `{tool_name}`** -> Status: `{status}`",
        # Tab 3: SQLite Memory & CRM
        "sec_memory_crm": "SQLite Persistent Agent Memory & CRM Records",
        "search_memory_crm_label": "Search Memory / CRM by email or company",
        "search_memory_matches": "**Agent Memory Matches:**",
        "search_crm_matches": "**CRM Contact Matches:**",
        "search_empty_caption": "Enter an email, name, or company above to inspect live SQLite Memory and CRM Data.",
        # Tab 4: Cost Tracker
        "sec_cost_tracker": "Cost Tracker & Budget Cap (`$0.05 USD`)",
        "metric_actual_cost": "Actual Run Cost",
        "metric_remaining_budget": "Remaining Budget",
        "metric_total_tokens": "Total Tokens (In / Out)",
        "metric_real_avg_cost": "Real Avg Cost / Task",
        "cost_raw_details_label": "Raw Cost Tracker Details (JSON)",
        # Tab 5: Audit Logs
        "sec_audit_logs": "Persistent SQLite Audit Logs",
        "audit_events_count": "Audit events recorded for this run (`{run_id}`): **{count}**",
        # Footer
        "footer_render_notice": (
            "Render Free Notice: Render Free uses an ephemeral filesystem — SQLite data and in-memory rate-limit/session "
            "counters reset on restart/redeploy. SQLite restart persistence is verified locally. "
            "APP_ACCESS_CODE is a Capstone demo guard, not a production IAM/OAuth/RBAC system."
        ),
        # Statuses
        "status_completed": "COMPLETED",
        "status_pending_approval": "PENDING_APPROVAL",
        "status_blocked": "BLOCKED",
        "status_stopped": "STOPPED",
        "status_failed": "FAILED",
        "status_success": "success",
        "status_denied": "denied",
        "status_error": "error",
        # Termination reasons
        "term_final_answer": "final_answer",
        "term_pending_approval": "pending_approval",
        "term_budget_limit": "budget_limit",
        "term_usage_limit": "usage_limit",
        "term_max_turns": "max_turns",
        "term_provider_error": "provider_error",
        "term_security_blocked": "security_blocked",
        "term_explicit_failure": "explicit_failure",
        # Priorities
        "prio_High": "High",
        "prio_Medium": "Medium",
        "prio_Low": "Low",
        # Intent Categories
        "intent_Enterprise Sales": "Enterprise Sales",
        "intent_SMB Sales": "SMB Sales",
        "intent_Partnership": "Partnership",
        "intent_Technical Support": "Technical Support",
        "intent_Vendor / Job Solicitation": "Vendor / Job Solicitation",
        "intent_Spam / Irrelevant": "Spam / Irrelevant",
        # Channels
        "channel_Website Contact Form": "Website Contact Form",
        "channel_Email": "Email",
        "channel_Chatbot": "Chatbot",
        "channel_LinkedIn": "LinkedIn",
        "channel_Contact Form": "Contact Form",
        # Known AccessGuard error translations
        "err_invalid_access_code": "Invalid access code.",
        "err_access_code_not_configured": "Access code is not configured in backend.",
        "err_session_expired": "Session expired; please re-enter the access code.",
        "err_session_unauthorized": "Session is not authorized; please verify the access code.",
    },
}


def normalize_language(lang: str) -> str:
    """Return a valid supported language code, defaulting to Arabic ('ar')."""
    if isinstance(lang, str) and lang.strip().lower() in SUPPORTED_LANGUAGES:
        return lang.strip().lower()
    return DEFAULT_LANGUAGE


def get_direction(lang: str) -> str:
    """Return 'rtl' for Arabic and 'ltr' for English."""
    return "rtl" if normalize_language(lang) == "ar" else "ltr"


def t(key: str, lang: str = DEFAULT_LANGUAGE, **kwargs) -> str:
    """Look up localized UI string by key and safely format placeholders."""
    active_lang = normalize_language(lang)
    table = TRANSLATIONS.get(active_lang, TRANSLATIONS[DEFAULT_LANGUAGE])
    template = table.get(key, TRANSLATIONS["en"].get(key, key))
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template


def translate_status(status: str, lang: str = DEFAULT_LANGUAGE) -> str:
    key = f"status_{str(status or '').strip().lower()}"
    if key in TRANSLATIONS[normalize_language(lang)]:
        return t(key, lang)
    return str(status or "").upper()


def translate_termination(reason: str, lang: str = DEFAULT_LANGUAGE) -> str:
    key = f"term_{str(reason or '').strip().lower()}"
    if key in TRANSLATIONS[normalize_language(lang)]:
        return t(key, lang)
    return str(reason or "")


def translate_priority(priority: str, lang: str = DEFAULT_LANGUAGE) -> str:
    key = f"prio_{str(priority or '').strip()}"
    if key in TRANSLATIONS[normalize_language(lang)]:
        return t(key, lang)
    return str(priority or t("not_available", lang))


def translate_intent(intent: str, lang: str = DEFAULT_LANGUAGE) -> str:
    key = f"intent_{str(intent or '').strip()}"
    if key in TRANSLATIONS[normalize_language(lang)]:
        return t(key, lang)
    return str(intent or t("not_available", lang))


def translate_channel(channel: str, lang: str = DEFAULT_LANGUAGE) -> str:
    key = f"channel_{str(channel or '').strip()}"
    if key in TRANSLATIONS[normalize_language(lang)]:
        return t(key, lang)
    return str(channel or "")


def translate_error_message(raw_message: str, lang: str = DEFAULT_LANGUAGE) -> str:
    """Translate known user-facing backend guard messages while preserving technical details."""
    msg = str(raw_message or "")
    if normalize_language(lang) == "en":
        return msg
    lower = msg.lower()
    if "invalid access code" in lower:
        return t("err_invalid_access_code", lang)
    if "not configured" in lower and "access code" in lower:
        return t("err_access_code_not_configured", lang)
    if "expired" in lower and "session" in lower:
        return t("err_session_expired", lang)
    if "not authorized" in lower or "unauthorized" in lower:
        return t("err_session_unauthorized", lang)
    return msg


def ltr_isolate(text: str) -> str:
    """Wrap numeric/technical values in Unicode LRI..PDI so RTL never reverses them."""
    return f"\u2066{text}\u2069"


def get_direction_css(lang: str = DEFAULT_LANGUAGE) -> str:
    """
    Generate Streamlit-compatible CSS enforcing full RTL for Arabic and full LTR for English,
    while isolating technical LTR elements (code, JSON, IDs, emails, URLs, numbers)
    and preventing metric truncation or detached list bullets.
    """
    direction = get_direction(lang)

    if direction == "rtl":
        return """
<style>
/* Full RTL layout for Arabic */
html, body,
[data-testid="stAppViewContainer"],
[data-testid="stMain"],
[data-testid="stSidebar"],
[data-testid="stSidebarContent"],
[data-testid="stHeader"] {
    direction: rtl;
    text-align: right;
}

[data-testid="stMarkdownContainer"],
[data-testid="stAlert"],
[data-testid="stCaptionContainer"],
[data-testid="stMetricLabel"],
[data-testid="stExpander"],
.stTextInput label,
.stTextArea label,
.stSelectbox label,
.stRadio label {
    direction: rtl;
    text-align: right;
}

/* Prevent mid-word clipping in sidebar alerts & allow metric values to wrap cleanly */
[data-testid="stAlert"] p,
[data-testid="stAlert"] code {
    overflow-wrap: break-word;
    word-break: normal;
}

[data-testid="stMetricValue"],
[data-testid="stMetricValue"] > div {
    direction: rtl;
    text-align: right;
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
    overflow-wrap: break-word !important;
    font-size: 1.45rem !important;
    line-height: 1.3 !important;
}

/* Fix RTL list bullets so bullets stay attached to text */
[data-testid="stMarkdownContainer"] ul {
    direction: rtl;
    text-align: right;
    padding-right: 1.25rem;
    padding-left: 0;
    list-style-position: inside;
}

/* Align open selectbox dropdown popovers to the right in Arabic */
[data-baseweb="popover"],
[data-baseweb="menu"],
[role="listbox"],
[role="option"] {
    direction: rtl;
    text-align: right;
}

.stTextInput input,
.stTextArea textarea {
    direction: auto;
    unicode-bidi: plaintext;
}

/* Tabs & horizontal groups flow right-to-left cleanly */
[data-baseweb="tab-list"] {
    direction: rtl;
    justify-content: flex-start;
}

/* Preserve LTR readability for technical tokens, JSON, code, emails, URLs, and decimals */
code, pre,
[data-testid="stJson"],
[data-testid="stCodeBlock"],
.ltr-tech {
    direction: ltr !important;
    text-align: left !important;
    unicode-bidi: isolate;
}
</style>
"""

    return """
<style>
/* Clean full LTR reset for English (no residual RTL styling) */
html, body,
[data-testid="stAppViewContainer"],
[data-testid="stMain"],
[data-testid="stSidebar"],
[data-testid="stSidebarContent"],
[data-testid="stHeader"] {
    direction: ltr;
    text-align: left;
}

[data-testid="stMarkdownContainer"],
[data-testid="stAlert"],
[data-testid="stCaptionContainer"],
[data-testid="stMetricLabel"],
[data-testid="stMetricValue"],
[data-testid="stExpander"],
.stTextInput label,
.stTextArea label,
.stSelectbox label,
.stRadio label,
.stTextInput input,
.stTextArea textarea,
[data-baseweb="popover"],
[data-baseweb="menu"],
[role="listbox"],
[role="option"] {
    direction: ltr;
    text-align: left;
}

[data-testid="stMetricValue"] > div {
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
    font-size: 1.45rem !important;
    line-height: 1.3 !important;
}

[data-baseweb="tab-list"] {
    direction: ltr;
    justify-content: flex-start;
}
</style>
"""
