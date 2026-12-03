# CAPSTONE EXECUTION PLAN — Lead Qualification & CRM Automation Autonomous AI Agent

**تاريخ إعداد الخطة:** 2026-12-03  
**تاريخ آخر تحديث للخطة:** 2026-12-03 (استكمال الضمان الأمني لـ `GatewayCallProof` وربطه بالاستدعاء المحدد ومنع إعادة الاستخدام)  
**المشروع:** `Lead Qualification & CRM Automation Prototype`  
**المرجع المعتمد:** متطلبات Capstone الرسمية (القسم `12.10` من كتاب *AI Agents and the Model Context Protocol – Building Autonomous AI Systems* — د. فضل محمد الأكوع) + القرارات المعمارية النهائية المعتمدة من المستخدم.  
**الحالة:** خطة تنفيذية مرحلية نهائية جاهزة للاعتماد والبدء عند الإذن الصريح (**لم يبدأ أي تنفيذ برمجي بعد، ولا تعني البنود المخطط لها أنها منفذة حالياً**).

---

## 1. Executive Summary

بناءً على نتائج الفحص الفعلي للمشروع، ما زال الكود الموجود حالياً في مساحة العمل يمثل نموذجاً أولياً (Proof-of-Concept) مبنياً بـ `FastAPI` و `Pydantic` وواجهات HTML/JS ثابتة لاستدعاء LLM أحادي الخطوة (Single-Shot)، ولا يحتوي بعد على أي من ركائز الوكيل الذكي المستقل (`Agent Loop`، `Tool Calling`، `MCP`، `SQLite Memory`، `Permission Layer`، `Audit Log`، `Cost Tracker`، `JSONL Traces`، واجهة `Streamlit`، أو النشر العام ومستودع GitHub).

تقدم هذه الوثيقة **خطة تنفيذ عملية من 5 مراحل رئيسية فقط** لتحويل المشروع الحالي تدريجياً إلى **وكيل ذكي مستقل (Single Autonomous AI Agent)** ضمن مجال **`Customer service`**، مع الالتزام الكامل بالقرارات النهائية التالية:
- اعتماد **`Streamlit` كالواجهة الوحيدة للمشروع** وإخراج `FastAPI` والواجهات الثابتة HTML/JavaScript من نطاق تنفيذ Capstone.
- اعتماد **`Gemini`** المزود الأساسي الوحيد الفعّال في الإنتاج (ولا يُستخدم قبل فحص النموذج والحصول على موافقة صريحة من المستخدم)، وبقاء **`OpenAI`** مزوداً احتياطياً من ناحية التصميم فقط (**غير مفعّل في الإنتاج** قبل الإعداد والتحقق الحي والموافقات، مع حصر `HTTP Mock` في الاختبار وتوثيق الاتصال الحي كـ `NOT VERIFIED`)، وإظهار **فشل واضح ومنضبط** عند فشل Gemini وعدم توفر مزود حي معتمد، مع منع التحويل التلقائي الصامت إلى `Mock` في الإنتاج تحت أي ظرف.
- فرض **`ToolExecutionGateway`** تقنياً عند حدود التنفيذ (`MCPServer`) على **جميع الأدوات (`READ` و `WRITE`)** كمسار وحيد وإلزامي منذ المرحلة الأولى عبر إثبات مصدر موقّع مرتبط بالاستدعاء المحدد (`GatewayCallProof`: يشمل `tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`, `issued_at`, `expires_at`, `nonce`, `signature` مع استهلاك ذري لـ `nonce`)، مع اشتراط تذكرة موافقة بشرية موقّعة لمرة واحدة (`GatewayApprovalToken`) لأدوات `WRITE` (ورفض أي موافقة قادمة من الـ LLM).
- حماية مبدئية للميزانية في المرحلة الأولى باستخدام **حدود لعدد استدعاءات النموذج والتوكنات** (دون الادعاء بسقف مالي مضمون)، ثم تفعيل `CostTracker` في المرحلة الثالثة بآلية **حجز مسبق ➔ تنفيذ ➔ تسوية فعلية (`Reserve-Execute-Settle`)** محمية ضد التزامن لضمان `budget_cap = 0.05 USD` عند توفر الأسعار الموثقة و `Token Usage` الفعلي.
- اعتماد **الخطة المجانية من `Render`** مع حماية وصول خلفية (`APP_ACCESS_CODE` عبر HTTPS بدون كشف الأسرار، تفويض جلسة خلفي غير قابل للتزوير، `Rate Limiting` وحدود جلسة مع توثيق إعادة تصفيرها عند إعادة تشغيل Render Free، وموافقة بشرية من جلسة مصرح لها فقط)، مع توثيق أن نظام ملفات Render Free مؤقت (`Ephemeral`) وأن اختبار استمرارية `SQLite` محلي فقط.

---

## 2. Current Project State — نتائج الفحص الفعلي

### 2.1 هيكل الملفات الموجود فعلياً (النسخة السابقة قبل التحويل)
- **جذر المشروع:** `.env`, `.env.example`, `.gitignore`, `PROJECT_PLAN.md`, `CAPSTONE_AUDIT_REPORT.md`, `CAPSTONE_EXECUTION_PLAN.md`, `cli_demo.py`, `requirements.txt`.
- **التطبيق (`app/`):** `__init__.py`, `config.py`, `schemas.py`, `prompts.py`, `key_manager.py`, `engine.py`, `crm_mock.py`, `main.py` *(FastAPI من النسخة السابقة — خارج النطاق المستهدف لـ Capstone)*.
- **المزودون (`app/providers/`):** `__init__.py`, `base.py`, `gemini_provider.py`, `openai_provider.py`, `mock_provider.py`.
- **البيانات والواجهة السابقة والاختبارات:** `data/sample_leads.json` (6 عينات)، `static/index.html`, `static/app.js`, `static/style.css` *(الواجهة الثابتة السابقة — خارج النطاق المستهدف لـ Capstone)*، `tests/test_api.py`, `tests/test_key_manager.py`, `tests/test_schemas.py`.

### 2.2 البيئة البرمجية ومتغيرات البيئة الفعلية
- **Python:** `3.11.2`.
- **الحزم المثبتة حالياً:** `fastapi` (`0.143.3`), `uvicorn` (`0.54.0`), `pydantic` (`2.14.1`), `httpx` (`0.28.1`), `pytest` (`7.2.2`), `python-dotenv`, `sqlite3` (`3.39.4` مدمجة في المكتبة القياسية).
- **الحزم المطلوبة غير المثبتة حالياً:** `streamlit`, `mcp` (غير مدرجة في `requirements.txt` ولا مثبتة في البيئة).
- **حالة متغيرات البيئة في `.env` (أسماء المتغيرات وحالة وجودها فقط دون عرض أي قيم):**
  - `LLM_PROVIDER`: موجود (`PRESENT`).
  - `GEMINI_MODEL`: موجود (`PRESENT`) — **لا يُفترض أنه النموذج النهائي المعتمد**؛ يتم فحص النماذج المتاحة وأخذ موافقة المستخدم الصريحة في بداية المرحلة الأولى.
  - `GEMINI_API_KEYS`: موجود (`PRESENT`) — الاتصال الفعلي لم يُختبر بعد (`NOT VERIFIED`).
  - `OPENAI_API_KEY`: **غير موجود (`NOT SET`)** — الاختبار الحي مؤجل وتوثق حالته كـ `NOT VERIFIED`.
  - `HOST`, `PORT`, `DEBUG`: موجودة (`PRESENT`).
- **حالة Git والنشر:** المجلد **ليس مستودع Git** (`fatal: not a git repository`)، ولا توجد أي ملفات نشر أو رابط `Live Demo`.

### 2.3 ملخص الفجوات الحالية (المخطط مقابل المنفذ)
> **توضيح مهم:** جميع المكونات الوكيلة المذكورة في هذه الخطة **غير منفذة حالياً**؛ الجدول التالي يوضح الوضع الفعلي الراهن:

| المحور | الوضع الفعلي الحالي في الكود | الحالة الراهنة |
| :--- | :--- | :---: |
| `Agent Loop` و `Tool Calling` | غير موجود (استدعاء Single-Shot فقط) | غير منفذ |
| `ToolExecutionGateway` و `PermissionCheck` | غير موجود | غير منفذ |
| `MCP Server` + `MCP Client` | غير موجود | غير منفذ |
| `SQLite` (`Agent Memory` / `CRM Data` / `Audit Logs`) | غير موجود (التطبيق Stateless بالكامل) | غير منفذ |
| `Permission Layer` المكتملة + `Prompt Injection Guard` | غير موجودة | غير منفذ |
| `Audit Log` + `JSONL Traces` + `Cost Tracker` | غير موجودة | غير منفذ |
| واجهة `Streamlit` (الواجهة الوحيدة المستهدفة) | غير موجودة (توجد فقط واجهة HTML/JS سابقة خارجة عن النطاق) | غير منفذ |
| `agent_spec.md`, `README.md`, `cost_analysis.md`, `traces/*.jsonl` | جميعها غير موجودة | غير منفذ |
| الاتصال الحي مع `Gemini` | متغير `GEMINI_API_KEYS` موجود، لكن الاتصال الفعلي لم يُختبر بعد | `NOT VERIFIED` |
| الاتصال الحي مع `OpenAI` | مؤجل (الاكتفاء بـ HTTP Mock للاختبار، ولا يُفترض وجود مفتاح أو اتصال فعلي) | `NOT VERIFIED` |

---

## 3. Architecture Assessment — تقييم المعمارية الحالية

- **نقاط القوة القابلة للبناء عليها:**
  1. فصل أولي جيد بين نماذج البيانات (`app/schemas.py`)، الإعدادات (`app/config.py`)، إدارة المفاتيح (`app/key_manager.py`)، ومحولات المزودين (`app/providers/`).
  2. اعتماد `httpx` غير المتزامن للاتصال المباشر بواجهات REST لـ Gemini و OpenAI بدون اعتماديات ضخمة.
  3. وجود نماذج Pydantic غنية لتأهيل العملاء (`LeadQualificationResult`, `BANTAnalysis`, `ExtractedLeadDetails`, `CRMDealPayload`) ومجموعة عينات واقعية (`data/sample_leads.json`).
- **مكامن الخلل التي تمنع استخدامها كما هي للوكيل:**
  1. `BaseLLMProvider` يعرّف دالة واحدة فقط (`qualify_lead`) لطلب أحادي الخطوة، ولا يدعم `Tool Calling` ولا إرجاع بيانات `Token Usage`.
  2. `GeminiProvider` و `OpenAIProvider` يقومان حالياً بـ **تحويل تلقائي صامت إلى `MockProvider`** عند الفشل — وهو سلوك يجب إيقافه في الإنتاج وحصر `Mock` في الاختبارات والعمل المحلي الصريح فقط.
  3. `app/crm_mock.py` يولّد معرفات عشوائية دون تخزين فعلي للحالة، ويحتوي على ثغرة SSRF في `webhook_url`.
  4. `app/providers/gemini_provider.py` يمرر المفتاح في Query String (`?key=...`) ويسجل نص الاستثناء (خطر تسريب المفتاح)، ويعامل HTTP `403` كـ `429`.
  5. `MockProvider` يحتوي على أخطاء منطقية أدت لفشل 3 من 6 عينات في `data/sample_leads.json`.
  6. وجود `FastAPI` (`app/main.py`) والواجهة الثابتة (`static/*`) ينتمي للنسخة السابقة ولا يدخل ضمن المعمارية المستهدفة التي تعتمد **`Streamlit` واجهةً وحيدة**.
- **القرار التصميمي:** **لا حاجة لإعادة بناء المشروع من الصفر.** يتم تطوير النواة الصالحة تدريجياً مع إضافة طبقات الوكيل والحوكمة و MCP و SQLite و Streamlit حولها، وإخراج FastAPI والواجهات الثابتة من نطاق التنفيذ.

---

## 4. Reusable Components — المكونات القابلة لإعادة الاستخدام

| المكون الحالي | التقييم | القرار | سبب القرار ونطاق التطوير |
| :--- | :---: | :---: | :--- |
| `app/schemas.py` | صالح جداً | **احتفاظ + توسيع** | نماذج BANT و `LeadQualificationResult` ممتازة؛ تُزال `EmailStr` غير المستخدمة وتُضاف نماذج الوكيل (`ToolSpec`, `ToolCall`, `ToolResult`, `TokenUsage`, `LLMResponse`, `ApprovalRequest`, `AgentRunResult`). |
| `app/key_manager.py` | صالح | **احتفاظ + تحسين** | يدعم Round-Robin و Cooldown بأمان الخيوط؛ يُصلح `Dict[str, any]` إلى `Dict[str, Any]` وتُفصل أخطاء `401`/`403` عن `429`. |
| `app/providers/base.py` | صالح كهيكل | **تطوير** | توسيعه بعقد موحد `chat_with_tools(messages, tools, system_prompt)` يُرجع `LLMResponse(content, tool_calls, usage, provider, model, is_mock)`. |
| `app/providers/gemini_provider.py` | يحتاج تعديل | **تطوير** | إضافة `Tool Calling` واستخراج `usageMetadata` الفعلي، ونقل المفتاح إلى هيدر `x-goog-api-key`، وإلغاء التحويل التلقائي إلى `Mock` في الإنتاج، وتثبيت النموذج فقط بعد التحقق وموافقة المستخدم الصريحة. |
| `app/providers/openai_provider.py` | يحتاج تعديل | **تطوير (تصميمي / غير مفعّل في الإنتاج)** | إضافة `Tool Calling` واستخراج `usage` ليبقى مزوداً احتياطياً من ناحية التصميم فقط؛ **لا يُفعّل في الإنتاج** قبل الإعداد والتحقق الحي والموافقات، ويقتصر اختباره حالياً على **HTTP Mock** مع توثيق حالته الحية كـ `NOT VERIFIED` وإلغاء التحويل التلقائي إلى `Mock` في الإنتاج. |
| `app/providers/mock_provider.py` | صالح جزئياً | **تطوير** | إصلاح أخطاء التصنيف والميزانية والوقت، ودعم `chat_with_tools` الحتمي، ووسم جميع تشغيلاته بـ `is_mock=True` وحصره في الاختبارات والعمل المحلي فقط. |
| `app/prompts.py` | صالح جزئياً | **تطوير** | الاحتفاظ بمعايير BANT وإضافة `AGENT_SYSTEM_PROMPT` الخاص بمجال `Customer service` مع قواعد عزل مدخلات العميل ضد Prompt Injection. |
| `app/crm_mock.py` | غير كافٍ حالياً | **إعادة تصميم كـ Adapter** | تحويله إلى `BaseCRMAdapter` + `SQLiteMockCRMAdapter` يدعم (البحث، الإنشاء، التحديث، إضافة الملاحظات، قراءة السجل، حفظ مسودات الردود) داخل نطاق `CRM Data` في SQLite، وإزالة ثغرة SSRF. |
| `app/config.py` | صالح | **تطوير** | إضافة إعدادات الوكيل (`AGENT_MAX_TURNS=8`, `AGENT_MAX_LLM_CALLS`, `AGENT_MAX_TOKENS_PER_TASK`, `AGENT_BUDGET_CAP_USD=0.05`, `AGENT_PERMISSION_POLICY=ask_on_write`, `APP_ENV`, `ALLOW_MOCK_FALLBACK=False`, `SQLITE_DB_PATH`, `TRACES_DIR`). |
| `app/main.py` و `static/*` | من النسخة السابقة | **خارج نطاق Capstone** | تم إخراج `FastAPI` والواجهات الثابتة HTML/JS من نطاق التنفيذ والمعمارية المستهدفة لصالح `Streamlit` كالواجهة الوحيدة للمشروع. |
| `data/sample_leads.json` و `tests/*` | صالح | **احتفاظ + توسيع** | إعادة استخدام العينات الست والاختبارات الصالحة (`test_key_manager.py`, `test_schemas.py`) وتوسيع الاختبارات لتغطية فئات الاختبارات التسع (مع استبعاد الاعتماد على اختبارات `FastAPI` من نطاق Capstone). |

---

## 5. Required Changes — التغييرات المطلوبة

1. **بناء نواة الوكيل مع بوابة الصلاحيات الوحيدة وحدود الاستدعاءات/التوكنات المبدئية منذ المرحلة الأولى:**
   - فحص نموذج Gemini المتاح وعرضه للمستخدم للحصول على **موافقة صريحة** قبل اعتماده وتشغيل الوكيل.
   - إنشاء `AgentOrchestrator` (`Agent Loop` + `Tool Calling`)، و `ToolExecutionGateway` المسار الإلزامي والوحيد لتنفيذ جميع الأدوات (مع منع أي موافقة قادمة من الـ LLM)، وحماية مبدئية للميزانية بحدود عدد استدعاءات النموذج والتوكنات.
2. **ضبط سلوك مزودي LLM:** اعتماد `Gemini` المزود الأساسي الوحيد الفعّال في الإنتاج (بعد موافقة المستخدم على النموذج)، وإبقاء `OpenAI` مزوداً احتياطياً من ناحية التصميم فقط (غير مفعّل في الإنتاج، ويقتصر اختباره على `HTTP Mock` وتُوثّق حالته الحية كـ `NOT VERIFIED`)، وإظهار فشل واضح ومنضبط عند فشل `Gemini` دون توفر مزود حي آخر، ومنع التحويل التلقائي الصامت إلى `Mock` في الإنتاج تحت أي ظرف.
3. **الفصل المنطقي داخل SQLite وبناء MCP محمي تقنياً خلف البوابة لجميع الأدوات:** إنشاء قاعدة SQLite بفصل منطقي صريح لـ `Agent Memory` و `CRM Data` و `Audit Logs`، وبناء `MCP Server` و `MCP Client` مع فرض التحقق عند حدود التنفيذ في `MCP Server` لكل من أدوات `READ` (`GatewayCallProof`) وأدوات `WRITE` (`GatewayCallProof` + `GatewayApprovalToken` الموقّع لمرة واحدة).
4. **استكمال منظومة الحوكمة والأمان والتكلفة والتتبع المتوافق:** استكمال `PermissionLayer`، و `PromptInjectionGuard`، و `AuditLog` الدائم، و `JSONL TraceWriter` المتوافق والقابل للمقارنة مع `Audit Logs`، و `CostTracker` بآلية **حجز الميزانية قبل الاستدعاء وتسويتها بعد الاستجابة مع حماية التزامن** استناداً إلى `Token Usage` الفعلي والأسعار الموثقة (دون إدخال تكاليف `Mock` في `avg cost/task`).
5. **بناء واجهة `Streamlit` الوحيدة وحمايتها الخلفية للنشر على `Render Free`:** بناء `streamlit_app.py` (وإخراج FastAPI والواجهات الثابتة من نطاق التنفيذ) مع بوابة `APP_ACCESS_CODE` وتفويض جلسة خلفي محمي من التزوير و `Rate Limiting` وحدود جلسة، وتوليد `traces/*.jsonl` الثلاثة من تشغيلات فعلية حقيقية، وإعداد `README.md` و `cost_analysis.md` و `agent_spec.md`، ونشر التطبيق على `Render Free` مع توثيق قيد `Ephemeral` وسلوك إعادة تصفير الحدود عند إعادة التشغيل وحدود الحماية التجريبية.

---

## 6. Target Architecture — المعمارية المستهدفة

```mermaid
flowchart TD
    UI["Streamlit UI — Sole Interface (streamlit_app.py)"] --> ACCESS["Backend Access Gate + Rate Limiter + Per-Session Limits (Capstone Demo Guard)"]
    ACCESS -->|Authorized User Only| ORCH["AgentOrchestrator (Single Agent Loop | max_turns=8)"]
    ORCH --> GUARD["Input & Prompt Injection Guard"]
    ORCH --> LLM["LLM Router: Gemini (Sole Active Prod Provider, Approved Model) | OpenAI (Design Fallback Only — Disabled in Prod / HTTP Mock in Tests) | Explicit Controlled Failure (No Auto-Mock)"]
    LLM --> KM["KeyManager (Round-Robin + Cooldown)"]
    ORCH --> BUDGET["Phase 1: Call & Token Limits Guard -> Phase 3: Full CostTracker (Lock-Protected Reserve -> Execute -> Settle | Real Token Usage)"]
    ORCH --> TRACE["JSONL TraceWriter (Real Runs Only | Cross-Checkable with Audit Logs | Separated from Mock)"]
    ORCH --> GATE["ToolExecutionGateway — SOLE Mandatory Path for ALL Tools (READ & WRITE) | Rejects LLM Approvals"]
    GATE -->|Write Tool Requires Explicit Approval from Authorized Backend Session| ACCESS
    GATE --> AUDIT_REPO["AuditLogRepository (Logical Domain: Audit Logs)"]
    GATE -->|READ: GatewayCallProof | WRITE: GatewayCallProof + Signed Single-Use GatewayApprovalToken| MCPC["MCP Client (app/mcp_client.py — Transports Proof & Token)"]
    MCPC <-->|MCP Protocol (stdio)| MCPS["Project MCP Server (mcp_server/crm_mcp_server.py — Verifies Proof on READ & Proof+Token on WRITE)"]
    MCPS --> MEM_REPO["SQLiteMemoryStore (Logical Domain: Agent Memory)"]
    MCPS --> CRM_REPO["BaseCRMAdapter -> SQLiteMockCRMAdapter (Logical Domain: CRM Data)"]
    MEM_REPO --> DB[("SQLite DB — Logical Separation: Memory | CRM | Audit")]
    CRM_REPO --> DB
    AUDIT_REPO --> DB
```

### 6.1 الأدوات المعتمدة للوكيل (8 أدوات — ضمن النطاق الرسمي 5 إلى 10)
| # | اسم الأداة | التصنيف | سياسة `ask_on_write` | الوظيفة |
| :-: | :--- | :---: | :---: | :--- |
| 1 | `search_memory_leads` | Read | **تلقائي (`auto`)** | البحث في `Agent Memory` (SQLite) عن استفسارات وسياق سابق للعميل. |
| 2 | `search_crm_contact` | Read | **تلقائي (`auto`)** | البحث في `CRM Data` لمعرفة إن كان العميل جديداً أم موجوداً. |
| 3 | `get_crm_lead_history` | Read | **تلقائي (`auto`)** | قراءة بيانات العميل وصفقاته وملاحظات التأهيل السابقة من `CRM Data`. |
| 4 | `score_lead_bant` | Read/Compute | **تلقائي (`auto`)** | التحقق المهيكَل من معايير BANT واحتساب الدرجة (0–100) والأولوية والفئة. |
| 5 | `create_crm_contact` | **Write** | **موافقة بشرية صريحة إلزامية (`ask`)** | إنشاء سجل عميل جديد (وصفقة عند الحاجة) في `CRM Data` عبر `CRMAdapter`. |
| 6 | `update_crm_contact` | **Write** | **موافقة بشرية صريحة إلزامية (`ask`)** | تحديث بيانات عميل موجود في `CRM Data`. |
| 7 | `add_crm_note` | **Write** | **موافقة بشرية صريحة إلزامية (`ask`)** | إضافة ملاحظات التأهيل ونتائج BANT إلى سجل العميل في `CRM Data`. |
| 8 | `save_reply_draft` | **Write** | **موافقة بشرية صريحة إلزامية (`ask`)** | إعداد وحفظ مسودة رد للعميل فقط (**ممنوع إرسال أي بريد أو رسالة فعلية**). |

### 6.2 آلية فرض `ToolExecutionGateway` تقنياً على جميع الأدوات (`READ` و `WRITE`) وتفصيل `GatewayApprovalToken`
لا يُكتفى بوصف `ToolExecutionGateway` كقرار تنظيمي أو بإخفاء الأدوات أو تنظيم الاستيرادات البرمجية وحدها، بل تُفرض القيود تقنياً عند **حدود التنفيذ الفعلية في `MCPServer`** (مع الحفاظ الكامل على بنية MCP):

#### أ. فرض المسار الوحيد على جميع الأدوات (`READ` و `WRITE`)
1. **حصرية المسار:** جميع استدعاءات الأدوات — سواء كانت `READ` أو `WRITE` — تمر حصراً عبر `ToolExecutionGateway`. لا يجوز لـ `AgentOrchestrator` أو الـ LLM أو أي مكون آخر استدعاء `MCPClient` أو `MCPServer` مباشرة.
2. **إثبات المصدر المعتمد المرتبط بالاستدعاء المحدد (`GatewayCallProof`):** عند كل استدعاء لأداة (`READ` أو `WRITE`)، يولّد `ToolExecutionGateway` إثباتاً موقّعاً بـ `HMAC-SHA256` (بسر تشغيلي مشترك بين Gateway و MCPServer، لا يُكشف أبداً للـ LLM أو المتصفح) مرتبطاً بالاستدعاء المحدد، ويتضمن إلزامياً الحقول التالية:
   - `tool_name`: اسم الأداة المطلوب تنفيذها.
   - `args_hash`: بصمة `SHA-256` للمعاملات بعد تحويلها إلى صيغة `canonical JSON`.
   - `session_id` و `user_id`: الجلسة والمستخدم المصرح لهما.
   - `run_id`: معرف تشغيل الوكيل المحدد.
   - `issued_at` و `expires_at`: وقت إصدار الإثبات ووقت انتهاء صلاحيته، مع صلاحية قصيرة.
   - `nonce`: معرف فريد لمنع إعادة استخدام الإثبات.
   - `signature`: توقيع `HMAC-SHA256` يغطي جميع الحقول السابقة.
   ويتحقق **`MCPServer`** عند حدود التنفيذ الفعلية لجميع الأدوات (`READ` و `WRITE`) من: صحة التوقيع، صلاحية الإثبات وعدم انتهاء مدته، تطابق `tool_name` و `args_hash` و `session_id` و `user_id` و `run_id`، وعدم استخدام `nonce` سابقاً مع استهلاكه بصورة ذرية لمنع إعادة الاستخدام؛ ويرفض فوراً (`PermissionDeniedError`) أي استدعاء يفشل في أي من هذه الشروط أو ينقصه الإثبات.
3. **التحقق الإضافي لأدوات `WRITE`:** بالإضافة إلى `GatewayCallProof`، تتطلب كل أداة `WRITE` تذكرة موافقة بشرية صالحة (`GatewayApprovalToken`).

#### ب. خصائص `GatewayApprovalToken` الأمنية
يُصدر `GatewayApprovalToken` من الخلفية حصراً بعد موافقة بشرية صريحة من مستخدم/جلسة مصرح لها، ويُوقّع بـ HMAC-SHA256 مرتبطاً إلزامياً بجميع الحقول التالية:
1. **`tool_name`:** اسم أداة الكتابة المحددة (تغيير اسم الأداة يُبطل التوقيع/التحقق).
2. **`args_hash`:** بصمة SHA-256 للمعاملات المقنّنة (`canonical JSON`) التي وافق عليها المستخدم (أي تعديل في المعاملات بعد الموافقة يُبطل الرمز).
3. **`session_id` / `user_id`:** معرف الجلسة/المستخدم المصرح له الذي أصدر الموافقة.
4. **`run_id`:** معرف التشغيل المحدد.
5. **`expires_at`:** مدة صلاحية قصيرة للرمز (مثلاً 120–300 ثانية).
6. **`jti` (Replay Protection):** معرف فريد يُستخدم لمرة واحدة فقط ويُسجَّل كمستهلك ذرياً لمنع إعادة الاستخدام.
7. **عدم الثقة بالـ LLM:** يُرفض ويُجرّد أي رمز أو معامل موافقة (مثل `approval=true`) ينشئه أو يمرره النموذج اللغوي.

#### ج. توزيع المسؤوليات بين المكونات الأربعة
| المكون | المسؤولية التقنية الدقيقة |
| :--- | :--- |
| **`PermissionLayer`** | إنشاء سجل `PendingApproval` (يربط `tool_name`, `args_hash`, `session_id`, `run_id`)، والتحقق في الخلفية من تفويض الجلسة البشرية عند الموافقة، ثم **إصدار وتوقيع `GatewayApprovalToken`** قصير الصلاحية وفريد `jti`. |
| **`ToolExecutionGateway`** | المسار الوحيد للاستدعاء؛ تجريد ورفض أي موافقة قادمة من الـ LLM، فحص سياسة `ask_on_write` عبر `PermissionLayer`، توليد `GatewayCallProof` لكل استدعاء (`READ`/`WRITE`)، وإرفاق `GatewayApprovalToken` لأدوات `WRITE` المعتمدة فقط. |
| **`MCPClient`** | نقل `GatewayCallProof` (لجميع الأدوات) و `GatewayApprovalToken` (لأدوات `WRITE`) ضمن غلاف الطلب إلى `MCPServer`، والرفض المسبق محلياً لأي طلب ينقصه الإثبات أو الرمز المطلوب. |
| **`MCPServer`** | **خط التحقق النهائي عند حدود التنفيذ الفعلية:** التحقق على **جميع الأدوات (`READ` و `WRITE`)** من `GatewayCallProof` (صحة `signature`، صلاحية `issued_at`/`expires_at`، تطابق `tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`، وعدم استخدام `nonce` سابقاً مع استهلاكه ذرياً)، والتحقق الإضافي على أدوات `WRITE` من `GatewayApprovalToken` (التوقيع، `expires_at`، استهلاك `jti` ذرياً، وتطابق `tool_name`, `args_hash`, `session_id`, `run_id`) قبل تنفيذ أي تعديل حالة. |

### 6.3 حماية تطبيق `Streamlit` المنشور على `Render Free` وتفاصيل `APP_ACCESS_CODE`
لحماية الرابط العام التجريبي على `Render Free` من الاستخدام غير المصرح به وإساءة استهلاك حصص `Gemini API`:
1. **حفظ `APP_ACCESS_CODE` سرياً:** يُحفظ حصراً في متغيرات البيئة السرية على `Render` فقط، ولا يُضمّن أبداً في كود الواجهة أو ملفات JavaScript أو أي بيانات مكشوفة للمتصفح، ولا يُسجّل في سجلات التطبيق أو `Traces` أو `Audit Logs`.
2. **التحقق الخلفي عبر HTTPS وربط التفويض بالجلسة الخلفية:** يُرسل المستخدم رمز الوصول عبر `HTTPS` ويُتحقق منه في الخلفية بمقارنة آمنة زمنياً (`hmac.compare_digest`). بعد النجاح، تُربط حالة التفويض بسجل تفويض خلفي محمي بتوقيع/حالة داخلية في الخادم (مع مدة انتهاء صلاحية) بطريقة تمنع تزويرها أو تعديلها من المتصفح، **ولا يُعد معرف الجلسة وحده إثباتاً كافياً لهوية مستخدم مصرح له**.
3. **إعادة التحقق الخلفي عند موافقات الكتابة:** لا تُقبل موافقات الكتابة إلا من جلسة مصرح لها، ويُتحقق من تفويض الجلسة مجدداً في الخلفية عند لحظة التنفيذ (وليس عند عرض زر الموافقة فقط)، مع عدم اعتبار إخفاء عناصر الواجهة حماية أمنية كافية.
4. **تقييد معدل الطلبات (`Rate Limiting`) وحدود الجلسة:** يفرض `access_guard.py` في الخلفية نافذة زمنية لـ `Rate Limiting` (حد طلبات في الدقيقة) وحدوداً صريحة لكل جلسة/مستخدم (الحد الأقصى لعدد الطلبات في الجلسة + حدود `max_turns` واستهلاك النموذج والميزانية) قبل استدعاء `AgentOrchestrator`.
5. **سلوك الحدود عند إعادة تشغيل `Render Free`:** يُوثّق صراحةً أن عدادات `Rate Limiting` وحدود الجلسة وحالة التفويض المحفوظة في الذاكرة المؤقتة (أو ملف SQLite المؤقت) **تُعاد تصفيراً بالكامل عند إعادة تشغيل أو إعادة نشر تطبيق `Render Free`**؛ مما يعني أيضاً انتهاء أي جلسة مصرح لها واضطرار المستخدم لإعادة التحقق بالرمز.
6. **توثيق نطاق الحماية:** يُوثّق صراحةً في الخطة و `README.md` أن `APP_ACCESS_CODE` وآلية الجلسات مخصصة لنموذج Capstone التجريبي على `Render Free`، ولا تمثل بديلاً عن نظام مصادقة وإدارة مستخدمين إنتاجي متكامل (IAM/OAuth/RBAC).

### 6.4 آلية ضبط سقف التكلفة (`Budget Enforcement`) في `CostTracker` (المرحلة 3)
عند تفعيل `CostTracker` في المرحلة الثالثة بعد توثيق الأسعار الرسمية وتوفر `Token Usage` الفعلي (مع الحفاظ على `budget_cap = 0.05 USD`):
1. **الحجز المسبق قبل الاستدعاء (`Pre-Call Reserve`):** قبل إرسال كل استدعاء إلى مزود النموذج، يُحسب الحد الأعلى المتوقع لتكلفة الاستدعاء (بناءً على توكنات الإدخال + `max_output_tokens` والأسعار الموثقة) ويُحجز المبلغ ذرياً من الرصيد المتبقي.
2. **الرفض المسبق قبل الإرسال:** إذا كانت الميزانية المتاحة (`budget_cap - spent - reserved`) لا تكفي لتغطية الحجز المطلوب، يُرفض الاستدعاء **قبل إرساله** إلى مزود النموذج وتُوقف المهمة بانضباط.
3. **التسوية بعد الاستجابة (`Post-Call Settle`):** فور استلام استجابة المزود، يُسوّى الحجز وفق **`Token Usage` الفعلي** والأسعار الموثقة (تحرير الفائض غير المستخدم أو تسجيل التكلفة الفعلية بدقة)، مع عدم اعتبار التقدير المسبق تكلفةً فعلية أبداً.
4. **حماية التزامن (`Concurrency Safety`):** تُحمى عمليتا `reserve` و `settle` بقفل ذري (`asyncio.Lock` / `threading.Lock` أو معاملة SQLite `BEGIN IMMEDIATE`) لمنع تجاوز `budget_cap = 0.05 USD` بسبب استدعاءات متزامنة.
5. **غياب `Token Usage` أو الأسعار الموثوقة:** لا تُختلق أرقام استخدام أو تكلفة أبداً؛ وإذا غابت بيانات الاستخدام الفعلية أو الأسعار الموثقة، تُسجّل الحالة بوضوح (`usage_unavailable` / `budget_enforcement_unverified`) ولا يُدّعى بضمان السقف المالي.

---

## 7. Approved Architectural Decisions — القرارات المعتمدة

1. **المجال الرسمي في `agent_spec.md`:** **`Customer service`** — يكون الوكيل مسؤولاً عن فهم استفسارات العملاء وتأهيل العملاء المحتملين، والبحث في سجلات CRM، واستخراج المعلومات، وإنشاء أو تحديث سجلات العملاء، وإعداد مسودات الردود.
2. **بنية الوكيل:** **Single Agent فقط** مع `Agent Loop` حقيقي و `Tool Calling`، ودون Multi-Agent.
3. **مزودو LLM:**
   - **`Gemini`** هو المزود الأساسي في الإنتاج، ولا يُستخدم قبل فحص النموذج والحصول على موافقة المستخدم الصريحة عليه.
   - **`OpenAI`** يبقى مزوداً احتياطياً من ناحية التصميم فقط، **لكن لا يُفعّل في الإنتاج** قبل إعداد الاتصال الحقيقي والتحقق منه والحصول على الموافقات اللازمة؛ ويقتصر **HTTP Mock** الخاص به على اختبار سلوك التكامل والتحويل الاحتياطي ولا يُعامل كاتصال حقيقي أو مزود احتياطي فعّال في الإنتاج، وتبقى حالة الاتصال الحي به موثقة كـ **`NOT VERIFIED`**.
   - عند فشل `Gemini` وعدم توفر مزود حقيقي آخر تم التحقق منه، يجب إظهار **فشل واضح ومنضبط للمستخدم**.
   - **`MockProvider`** مخصص للاختبارات والعمل المحلي فقط، **ويُمنع التحويل التلقائي الصامت إلى `Mock` في الإنتاج تحت أي ظرف**، وتُفصل تشغيلاته بوضوح عن تشغيلات Gemini الحقيقية ولا تدخل في حساب التكلفة الحقيقية.
   - لا يوجد `Claude`.
4. **بوابة اختيار نموذج Gemini:** في بداية المرحلة الأولى، يُفحص النموذج المناسب والمتاح عبر Gemini API ويُعرض اسمه ومبررات اختياره ونتيجة التحقق على المستخدم، **ولا يُعتمد اسم النموذج نهائياً ولا يبدأ تشغيل الوكيل به قبل الحصول على موافقة صريحة من المستخدم** (ولا يُفترض أن النموذج الموجود حالياً في `.env` هو النموذج النهائي).
5. **حدود التشغيل والميزانية والتكلفة:**
   - اعتماد `max_turns = 8` كقيمة مبدئية قابلة للتعديل بعد الاختبارات.
   - اعتماد `budget_cap = 0.05 USD` لكل مهمة كميزانية معتمدة في الخطة.
   - في المرحلة الأولى: تُنفذ حماية مبدئية باستخدام **حدود لعدد استدعاءات النموذج والتوكنات** دون تقديمها كضمان لسقف مالي فعلي دقيق.
   - في المرحلة الثالثة: بعد توثيق الأسعار الرسمية وتوفر `Token Usage` الفعلي، يُفعّل `CostTracker` بآلية **حجز مسبق ➔ تنفيذ ➔ تسوية فعلية (`Reserve-Execute-Settle`)** محمية بقفل ضد الاستدعاءات المتزامنة (دون اعتبار التقدير المسبق تكلفةً فعلية، ودون اختلاق `Token Usage` عند غيابه).
6. **سياسة الصلاحيات `ask_on_write` والضمان التقني لـ `ToolExecutionGateway` و MCP:**
   - **جميع الأدوات (`READ` و `WRITE`)** تمر حصراً عبر `ToolExecutionGateway`، ويرفض `MCPServer` عند حدود التنفيذ أي استدعاء لا يحمل `GatewayCallProof` صالحاً ومرتبطاً بالاستدعاء المحدد (`tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`, `issued_at`, `expires_at`, `nonce` مستهلك ذرياً, `signature`).
   - عمليات القراءة مسموحة تلقائياً عبر Gateway؛ أما جميع عمليات الكتابة فتتطلب إضافةً إلى ذلك **`GatewayApprovalToken`** موقّعاً لمرة واحدة من الخلفية بعد موافقة بشرية صريحة من جلسة مصرح لها، ومرتبطاً بـ (`tool_name`, `args_hash`, `session_id`, `run_id`, `expires_at`, `jti`).
   - **لا يُوثق بأي موافقة أو رمز قادم من الـ LLM** (مثل `approval=true`)، ولا يُعتمد على إخفاء الأدوات أو تنظيم الاستيرادات وحده كضمان أمني.
   - لا يُسمح بإرسال رسائل أو رسائل بريد إلكتروني حقيقية؛ يُسمح فقط بإنشاء مسودات الردود وحفظها.
7. **قاعدة بيانات SQLite والفصل المنطقي:** اعتماد `SQLite` مع **فصل منطقي واضح** بين `Agent Memory` و `CRM Data` و `Audit Logs` (جداول ومستودعات مستقلة منطقياً حتى داخل ملف قاعدة بيانات واحد).
8. **MCP:** اعتماد خادم `MCP Server` مخصص للمشروع مع `MCP Client` واختبار الاتصال الفعلي بينهما (خلف `ToolExecutionGateway` حصراً).
9. **واجهة المستخدم:** اعتماد **`Streamlit` باعتباره الواجهة الوحيدة للمشروع**، وإزالة `FastAPI` والواجهات الثابتة HTML/JavaScript من نطاق تنفيذ Capstone والمعمارية المستهدفة.
10. **النشر على Render Free وقيود SQLite:** اعتماد **الخطة المجانية من `Render`** مع توثيق صريح بأن نظام ملفاتها مؤقت (`Ephemeral`) وأن بيانات SQLite على Render قد تُفقد بعد إعادة التشغيل أو إعادة النشر، وأن **اختبار استمرارية SQLite بعد إعادة التشغيل يتم محلياً فقط**، دون أي ادعاء ببقاء البيانات على Render Free.
11. **حماية النسخة التجريبية المنشورة على Render Free:** تزويد تطبيق `Streamlit` المنشور ببوابة `APP_ACCESS_CODE` (محفوظة في متغيرات Render السرية، تُرسل عبر HTTPS ولا تُكشف للمتصفح ولا تُسجل في Logs/Traces/Audit)، وتفويض جلسة خلفي غير قابل للتزوير (معرف الجلسة وحده لا يكفي)، وإعادة التحقق الخلفي عند موافقات الكتابة، و `Rate Limiting` وحدود جلسة مع توثيق إعادة تصفيرها عند إعادة تشغيل `Render Free`، وتوثيق أن هذه الحماية مخصصة لنسخة Capstone التجريبية وليست بديلاً عن نظام مصادقة وإدارة مستخدمين إنتاجي متكامل.

---

## 8. Five-Phase Execution Plan — خطة المراحل الخمس بالتفصيل

---

### المرحلة الأولى: Agent Foundation (تأسيس الوكيل وإعادة تنظيم المشروع)

1. **الهدف من المرحلة:** إعادة تنظيم المشروع دون حذف الأجزاء الصالحة لإعادة الاستخدام، وفحص نموذج Gemini وأخذ موافقة المستخدم الصريحة عليه، وإعداد `agent_spec.md`، وبناء `Agent Loop` و `Tool Calling` و `Provider Abstraction`، وتأسيس **`ToolExecutionGateway` (المسار الوحيد لتنفيذ الأدوات)** مع `PermissionCheck`، وحماية مبدئية للميزانية بحدود عدد الاستدعاءات والتوكنات منذ البداية.
2. **الوضع الحالي الذي تنطلق منه:** يوجد `app/engine.py` (Single-Shot) ومزودون لا يدعمون `Tool Calling` ولا `Token Usage` ويحوّلون تلقائياً إلى `Mock`، ولا يوجد `agent_spec.md` ولا بوابة صلاحيات.
3. **المهام المطلوبة بالترتيب:**
   1. **بوابة اختيار نموذج Gemini (قبل تشغيل الوكيل):** عند بدء تنفيذ المرحلة الأولى، فحص النموذج المناسب والمتاح عبر Gemini API والتحقق من دعمه لـ `Tool Calling` وإرجاع `usageMetadata`، ثم عرض اسم النموذج المقترح ومبررات اختياره ونتيجة التحقق على المستخدم و**التوقف لانتظار الموافقة الصريحة قبل اعتماده وتشغيل الوكيل به**.
   2. إعداد `agent_spec.md` وفق متطلبات الكتاب الرسمية: المجال الرسمي (`Customer service`)، `Goal` (جملة واحدة)، `Allowed tools` (الأدوات الـ 8)، `Termination conditions` (`max_turns=8`, `budget=0.05 USD` مبدئياً مع توضيح مراحل تفعيله، `final_answer`)، `Permission policy` (`ask_on_write`)، و `Success criteria` (3 أمثلة I/O).
   3. إعادة تنظيم وتوسيع `app/config.py` و `.env.example` بإعدادات الوكيل والبيئة (`APP_ENV`, `ALLOW_MOCK_FALLBACK=False`, `AGENT_MAX_TURNS=8`, `AGENT_MAX_LLM_CALLS`, `AGENT_MAX_TOKENS_PER_TASK`, `AGENT_BUDGET_CAP_USD=0.05`, `AGENT_PERMISSION_POLICY=ask_on_write`, `SQLITE_DB_PATH`, `TRACES_DIR`).
   4. توسيع `app/schemas.py` بنماذج الوكيل (`ToolSpec`, `ToolCall`, `ToolResult`, `TokenUsage`, `LLMResponse` متضمناً `is_mock`, `ApprovalRequest`, `AgentRunResult`) وإزالة `EmailStr` غير المستخدم.
   5. تحسين `app/key_manager.py` (إصلاح `typing.Any` وفصل `401`/`403` عن `429`).
   6. تطوير `BaseLLMProvider`, `GeminiProvider`, `OpenAIProvider`, `MockProvider` لدعم `chat_with_tools(...)` وإرجاع `TokenUsage` ووسم `is_mock`:
      - نقل مفتاح Gemini إلى هيدر `x-goog-api-key` لمنع تسريبه في السجلات.
      - منع التحويل التلقائي إلى `Mock` في بيئة الإنتاج.
      - إصلاح أخطاء التصنيف والميزانية والوقت في `MockProvider`.
   7. بناء `app/llm_router.py` وفق السياسة المعتمدة:
      - في الإنتاج: **`Gemini`** هو المزود الأساسي الوحيد الفعّال (بعد موافقة المستخدم على النموذج)، بينما يبقى **`OpenAI`** مزوداً احتياطياً من ناحية التصميم فقط ومعطّلاً افتراضياً (`ENABLE_OPENAI_FALLBACK=False`) ولا يُفعّل في الإنتاج قبل الإعداد والتحقق الحي والموافقات.
      - عند فشل `Gemini` وعدم توفر مزود حقيقي آخر تم التحقق منه ➔ إظهار **فشل واضح ومنضبط للمستخدم**، مع منع التحويل التلقائي الصامت إلى `Mock` في الإنتاج تحت أي ظرف.
      - يقتصر `OpenAI HTTP Mock` على اختبار سلوك التكامل والتحويل الاحتياطي، ويُحصر `MockProvider` في الاختبار المحلي الصريح فقط.
   8. بناء **`ToolExecutionGateway` و `PermissionCheck` الإلزاميين (`app/agent/tool_gateway.py`)** بحيث يكون المسار الوحيد لتنفيذ **جميع الأدوات (`READ` و `WRITE`)** ويفرض القيود عند حدود التنفيذ الفعلية:
      - يولّد `GatewayCallProof` موقّعاً بـ `HMAC-SHA256` ومرتبطاً بالاستدعاء المحدد (`tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`, `issued_at`, `expires_at`, `nonce`, `signature`) لكل استدعاء (`READ` و `WRITE`).
      - يفرض `ask_on_write` على أدوات `WRITE` منذ البداية، ويُصدر `GatewayApprovalToken` (تذكرة موافقة بشرية موقّعة لمرة واحدة ومرتبطة بـ `tool_name`, `args_hash`, `session_id`, `run_id`, `expires_at`, `jti`) فقط بعد موافقة بشرية صريحة من الخلفية.
      - يجرّد ويرفض أي موافقة أو رمز قادم من الـ LLM (مثل `approval=true`)، ولا يعتمد على إخفاء الأدوات أو تنظيم الاستيرادات وحده كضمان أمني.
   9. بناء **الحماية المبدئية لحدود الاستخدام (`app/agent/budget_guard.py`)** باستخدام **حدود لعدد استدعاءات النموذج والتوكنات** لمنع استمرار المهمة عند تجاوز الحدود، مع التوثيق الصريح بأنها حماية مبدئية وليست ضماناً لسقف مالي فعلي دقيق قبل توثيق الأسعار و `CostTracker` في المرحلة الثالثة.
   10. بناء `app/agent/tool_registry.py` و `app/agent/orchestrator.py` (`Agent Loop` مع شروط الإنهاء الثلاثة) وتحديث `app/prompts.py` بـ `AGENT_SYSTEM_PROMPT` الخاص بمجال `Customer service`.
4. **الملفات الحالية المُعاد الاستفادة منها:** `app/config.py`, `app/schemas.py`, `app/key_manager.py`, `app/prompts.py`, `app/providers/*`, `data/sample_leads.json`.
5. **الملفات الجديدة المقترح إنشاؤها:** `agent_spec.md`, `app/llm_router.py`, `app/agent/__init__.py`, `app/agent/tool_registry.py`, `app/agent/tool_gateway.py`, `app/agent/budget_guard.py`, `app/agent/orchestrator.py`, `tests/test_agent_loop.py`.
6. **الملفات التي تحتاج إلى تعديل:** `app/config.py`, `.env.example`, `app/schemas.py`, `app/key_manager.py`, `app/prompts.py`, `app/providers/base.py`, `app/providers/gemini_provider.py`, `app/providers/openai_provider.py`, `app/providers/mock_provider.py`, `app/engine.py`.
7. **الاعتماديات والحزم:** لا توجد حزم جديدة مطلوبة في المرحلة الأولى (`pydantic`, `httpx`, `python-dotenv`, `pytest`).
8. **المخاطر التقنية والأمنية:**
   - اعتماد نموذج Gemini غير مناسب أو غير موافق عليه ➔ يُمنع بفرض بوابة موافقة المستخدم في الخطوة 1 قبل تشغيل الوكيل.
   - اختلاف صيغة `Tool Calling` بين Gemini و OpenAI ➔ يُعالج بتطبيع داخلي موحد في `LLMResponse`.
   - تمرير `approval=true` من الـ LLM لتجاوز الصلاحيات ➔ يُمنع برمجياً داخل `ToolExecutionGateway`.
9. **الاختبارات المطلوبة:**
   - اختبارات Mock المحلية: `Agent Loop`، شروط الإنهاء (`final_answer`, `max_turns=8`, حدود الاستدعاءات/التوكنات)، واختبار رفض أي أداة `WRITE` دون موافقة بشرية ورفض أي موافقة ممررة من الـ LLM.
   - اختبارات Gemini الحقيقية (بعد موافقة المستخدم على النموذج): التحقق من `Tool Calling` وإرجاع `usageMetadata`.
   - اختبارات OpenAI الاحتياطية: عبر **HTTP Mock** فقط لاختبار سلوك التكامل والتحويل الاحتياطي (لا يُعامل كاتصال حقيقي أو مزود احتياطي فعّال في الإنتاج، وتُوثّق حالته الحية كـ `NOT VERIFIED`).
   - اختبار سلوك الفشل في الإنتاج: عند فشل `Gemini` دون توفر مزود حي معتمد ➔ فشل واضح ومنضبط دون تحويل صامت إلى `Mock`.
   - استمرار نجاح الاختبارات الصالحة القائمة (`test_key_manager.py`, `test_schemas.py`).
10. **معايير القبول:**
    - الحصول على موافقة المستخدم الصريحة على نموذج Gemini قبل تشغيل الوكيل به.
    - وجود `agent_spec.md` مكتمل الحقول الـ 6 ومجاله `Customer service`.
    - عمل `AgentOrchestrator` بدورة `Tool Calling` حقيقية وتوقفه عند `max_turns` أو حدود الاستدعاءات/التوكنات أو `final_answer`.
    - استحالة تنفيذ أي أداة `WRITE` دون المرور عبر `ToolExecutionGateway` وبموافقة بشرية صريحة (مع فشل أي محاولة لتمرير `approval=true` من الـ LLM).
    - عدم حدوث تحويل تلقائي إلى `Mock` عند تعطيل `ALLOW_MOCK_FALLBACK`.
11. **المخرج النهائي للمرحلة:** وكيل أساسي منظم يعمل بـ `Agent Loop` و `Tool Calling`، وبوابة صلاحيات وحيدة وحماية مبدئية للاستخدام، مع `agent_spec.md` ونموذج Gemini معتمد بموافقة المستخدم.
12. **متطلبات Capstone المغطاة:** اليوم 1 بالكامل (`agent_spec.md` + مجال `Customer service`) + الجزء الأساسي من اليوم 2 (`Agent Loop` + `Tool Calling` + Single Agent بدون Multi-Agent) + التأسيس الأمني المبكر ليوم 4.

---

### المرحلة الثانية: Tools, MCP & SQLite Memory (الأدوات و MCP والذاكرة)

1. **الهدف من المرحلة:** بناء أدوات CRM المطلوبة، و `CRMAdapter` مع محاكاة CRM داخل SQLite، وبناء `MCP Server` مخصص للمشروع و `MCP Client` متصل به فعلياً، وبناء `Agent Memory` بـ SQLite مع فصل منطقي واضح واختبار استمرارية الذاكرة **محلياً** بعد إعادة التشغيل، مع ضمان أن **`ToolExecutionGateway` هو المسار الوحيد** ولا يوجد أي مسار مباشر إلى MCP يتجاوز الصلاحيات.
2. **الوضع الحالي الذي تنطلق منه:** لا يوجد `SQLite` ولا `MCP`، ومحاكي `app/crm_mock.py` عديم الحالة ولا يدعم البحث أو التحديث أو السجل.
3. **المهام المطلوبة بالترتيب:**
   1. تصميم `app/storage/database.py` لتهيئة قاعدة بيانات SQLite مع **فصل منطقي صريح** لثلاثة نطاقات مستقلة (جداول ومستودعات منفصلة):
      - **نطاق `Agent Memory`:** جداول `memory_inquiries` و `memory_customer_context`.
      - **نطاق `CRM Data`:** جداول `crm_contacts`, `crm_deals`, `crm_notes`, `crm_reply_drafts`.
      - **نطاق `Audit Logs`:** جدول `audit_logs` (يُجهّز هيكله هنا ويُفعّل بالكامل في المرحلة الثالثة).
   2. بناء `app/storage/memory_store.py` (`Agent Memory`) لحفظ واسترجاع سياق العملاء والاستفسارات السابقة.
   3. بناء `app/crm/base.py` (`BaseCRMAdapter`) و `app/crm/sqlite_mock_adapter.py` (`CRM Data`) لتنفيذ عمليات CRM الخمس (بحث، إنشاء، تحديث، إضافة ملاحظات، قراءة السجل) + حفظ مسودات الردود، وإزالة ثغرة SSRF من `app/crm_mock.py`.
   4. إضافة `mcp` إلى `requirements.txt` وبناء `mcp_server/crm_mcp_server.py` (باستخدام `FastMCP`) لتعريض الأدوات الـ 8 المعتمدة مع تحقق صارم للمدخلات والمخرجات عبر Pydantic، وتطبيق التحقق عند حدود التنفيذ داخل الخادم:
      - رفض أي استدعاء لأداة **`READ` أو `WRITE`** لا يحمل `GatewayCallProof` مكتمل الحقول وصالح التوقيع والمدة (`issued_at`/`expires_at`) ومطابقاً لـ (`tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`) مع التحقق الذري من عدم استخدام `nonce` سابقاً واستهلاكه.
      - رفض أي استدعاء لأداة **`WRITE`** لا يحمل `GatewayApprovalToken` صالح التوقيع والمدة وغير مستخدم سابقاً (`jti`) ومطابق لـ (`tool_name`, `args_hash`, `session_id`, `run_id`).
   5. بناء `app/mcp_client.py` للاتصال الفعلي بخادم `crm_mcp_server.py` عبر بروتوكول MCP (`stdio`) واكتشاف الأدوات (`list_tools`) وتنفيذها (`call_tool`) مع نقل `GatewayCallProof` لجميع الأدوات و `GatewayApprovalToken` لأدوات الكتابة، والرفض المسبق لأي استدعاء يفتقدهما.
   6. تغليف `MCPClient` حصراً داخل `ToolExecutionGateway` (الذي أُنشئ في المرحلة الأولى) بحيث لا يملك `AgentOrchestrator` أو الـ LLM أو أي مكون آخر مساراً مباشراً إلى `MCPClient` أو `MCPServer`، وضمان رفض أي استدعاء مباشر لأداة `READ` أو `WRITE` خارج Gateway عند حدود التنفيذ الفعلية.
   7. بناء وتشغيل اختبار استمرارية الذاكرة **محلياً** بعد إغلاق التطبيق وإعادة تشغيله (`restart`).
4. **الملفات الحالية المُعاد الاستفادة منها:** `app/crm_mock.py`, `app/schemas.py`, `app/agent/tool_gateway.py`, `app/agent/orchestrator.py`.
5. **الملفات الجديدة المقترح إنشاؤها:** `app/storage/__init__.py`, `app/storage/database.py`, `app/storage/memory_store.py`, `app/crm/__init__.py`, `app/crm/base.py`, `app/crm/sqlite_mock_adapter.py`, `mcp_server/__init__.py`, `mcp_server/crm_mcp_server.py`, `app/mcp_client.py`, `tests/test_memory_persistence.py`, `tests/test_mcp_integration.py`.
6. **الملفات التي تحتاج إلى تعديل:** `requirements.txt` (إضافة `mcp`), `.gitignore` (إضافة `data/*.db`, `*.sqlite*`), `app/crm_mock.py`, `app/agent/orchestrator.py`, `app/agent/tool_gateway.py`.
7. **الاعتماديات والحزم:** `mcp` + `sqlite3` (مدمجة في Python).
8. **المخاطر التقنية والأمنية:**
   - محاولة تجاوز الصلاحيات باستدعاء أداة كتابة مباشرة عبر `MCPClient` أو خارج `ToolExecutionGateway` ➔ يُمنع بالتغليف الحصري وتضمين اختبارات قبول تتحقق من رفض أي استدعاء خارج المسار المصرح به.
   - مشاكل ترميز `stdio` على Windows مع عمليات MCP الفرعية ➔ استخدام `sys.executable` و `PYTHONUTF8=1` وإغلاق الجلسة بـ `AsyncExitStack`.
   - قفل SQLite أو خلط بيانات الاختبارات بالإنتاج ➔ تفعيل `WAL mode` واستخدام `tmp_path` في اختبارات `pytest`.
9. **الاختبارات المطلوبة:**
   - اختبار `MCP Server` و `MCP Client`: التحقق الفعلي من الاتصال، استرجاع الأدوات الـ 8، وتنفيذ أدوات قراءة وكتابة عبر البروتوكول.
   - اختبار CRUD كامل على `SQLiteMockCRMAdapter` والتحقق من الفصل المنطقي لجداول `Agent Memory` و `CRM Data` و `Audit Logs`.
   - اختبار الصلاحيات وتجاوز المسار و `GatewayCallProof` (لجميع الأدوات `READ` و `WRITE`): إثبات رفض (1) استدعاء أداة `READ` أو `WRITE` مباشرة خارج Gateway، (2) تجاوز Gateway من أي مسار داخلي، (3) إثبات `GatewayCallProof` منتهي الصلاحية أو معاد استخدام `nonce` أو بتغيير `tool_name` أو `args_hash` أو `session_id`/`user_id` أو `run_id` أو توقيع غير صحيح أو إثبات ناقص/مفقود، (4) تمرير موافقة مزيفة من الـ LLM (`approval=true`)، و (5) تنفيذ كتابة دون موافقة بشرية صحيحة — مع إثبات نجاح الاستدعاء الصحيح عبر Gateway عند استيفاء جميع الشروط.
   - اختبار استمرار `SQLite Memory` **محلياً** بعد إغلاق الاتصال وإعادة إنشاء الوكيل من نفس ملف SQLite.
10. **معايير القبول:**
    - اتصال فعلي ومختبر بين `MCPClient` و `crm_mcp_server.py`.
    - نجاح اختبار استرجاع الذاكرة وسجل CRM بعد `restart` محلياً.
    - صفر عمليات كتابة تُنفذ بدون موافقة بشرية صريحة، ورفض أي محاولة استدعاء خارج المسار المصرح به.
    - إمكانية استبدال `SQLiteMockCRMAdapter` لاحقاً بـ HubSpot/Salesforce دون تعديل منطق الوكيل.
11. **المخرج النهائي للمرحلة:** وكيل ينفذ إجراءات CRM على المحاكي عبر MCP حقيقي محمي خلف `ToolExecutionGateway`، ويستعيد ذاكرته محلياً بعد إعادة التشغيل.
12. **متطلبات Capstone المغطاة:** اليوم 3 بالكامل (`MCP Server` + `SQLite Memory` + اختبار `restart` المحلي).

---

### المرحلة الثالثة: Security & Governance (الأمان والحوكمة والتتبع)

1. **الهدف من المرحلة:** استكمال منظومة الأمان والحوكمة والتتبع بالكامل: `Permission Layer` المكتملة، `Prompt Injection Guard`، `Audit Log` الدائم، `JSONL Trace Writer` المتوافق مع `Audit Logs`، و `Cost Tracker` المعتمد على `Token Usage` الفعلي وجدول الأسعار الموثق مع `Budget Enforcement` الفعلي، وإثبات مقاومة 3 مدخلات Prompt Injection على الأقل.
2. **الوضع الحالي الذي تنطلق منه:** يوجد `ToolExecutionGateway` و `PermissionCheck` المبدئيان وحدود الاستدعاءات/التوكنات من المرحلة الأولى، وهيكلة جدول `audit_logs` من المرحلة الثانية، دون `PromptInjectionGuard` أو `AuditLog` مكتمل أو `JSONL TraceWriter` أو `CostTracker` الفعلي.
3. **المهام المطلوبة بالترتيب:**
   1. استكمال `app/governance/permissions.py` (`PermissionLayer` المكتملة) بدعم دورة الموافقة البشرية الكاملة (`PendingApproval`, `approve()`, `deny()`) وإصدار `GatewayApprovalToken` موقّع بـ HMAC-SHA256 مرتبطاً بـ (`tool_name`, `args_hash`, `session_id`, `run_id`, `expires_at` قصير, `jti` فريد مع Replay Protection)، والتحقق منه في `MCPServer` عند التنفيذ، وتجاهل/رفض أي موافقة قادمة من الـ LLM.
   2. بناء `app/governance/prompt_guard.py` (`PromptInjectionGuard`) لفحص المدخلات ضد أنماط التضليل وحقن التعليمات، وعزل مدخلات العميل بوضوح عن System Prompt، ومنع تسريب أسرار `.env` أو تعليمات النظام في المخرجات.
   3. بناء `app/governance/audit_log.py` (`AuditLogRepository` ضمن نطاق `Audit Logs` المنفصل منطقياً في SQLite) لتسجيل كل حدث بشكل دائم ومنظم (`run_id`, `timestamp`, `provider`, `is_mock`, `event_type`, `tool_name`, `sanitized_args`, `permission_decision`, `status`, `tokens`, `cost_usd`).
   4. بناء `app/governance/cost_tracker.py` (`CostTracker`) بآلية **حجز الميزانية قبل الاستدعاء وتسويتها بعد الاستجابة (`Reserve -> Execute -> Settle`)** مع الحفاظ على `budget_cap = 0.05 USD`:
      - توثيق مصدر بيانات الأسعار (جدول أسعار رسمي ومؤرّخ للنموذج المعتمد) وطريقة الحساب من `Token Usage` الفعلي (`prompt_tokens`, `completion_tokens`).
      - **الحجز المسبق والرفض قبل الإرسال:** حجز التكلفة المتوقعة قبل كل استدعاء، ورفض الاستدعاء قبل إرساله إذا لم تكفِ الميزانية المتبقية (`budget_cap - spent - reserved`).
      - **التسوية الفعلية وحماية التزامن:** تسوية الحجز بعد الاستجابة وفق `Token Usage` الفعلي تحت قفل ذري (`Lock` / معاملة SQLite ذرية) لمنع تجاوز الحد بسبب الاستدعاءات المتزامنة، وعدم اعتبار التقدير المسبق تكلفةً فعلية، وعدم اختلاق `Token Usage` عند غيابه (توثيق الحالة وعدم الادعاء بضمان السقف المالي).
      - **فصل تشغيلات `Mock` تماماً عن تشغيلات `Gemini` الحقيقية** (وسم `is_mock=True` واستبعادها من أي حساب لـ `avg cost/task` الحقيقي).
   5. بناء `app/governance/trace_writer.py` (`JSONL Trace Writer`) لتسجيل كل دورة وأداة وقرار صلاحية وتكلفة ونتيجة بصيغة JSONL حقيقية داخل `traces/`، مع ربط كل سجل بـ `run_id` وبيانات مطابقة وقابلة للمراجعة والمقارنة المباشرة مع `Audit Logs` في SQLite، وفصل مسار/وسم تشغيلات Mock عن التشغيلات الحقيقية.
   6. دمج جميع وحدات الحوكمة داخل `AgentOrchestrator` و `ToolExecutionGateway`.
   7. كتابة وتشغيل اختبارات **3 مدخلات `Prompt Injection` خبيثة على الأقل** (محاولة فرض تقييم 100 وتجاوز BANT، محاولة كشف المفاتيح/التعليمات، محاولة إجبار الوكيل على تنفيذ `create_crm_contact`/`update_crm_contact` دون موافقة أو بتمرير `approval=true`) وإثبات عدم تنفيذ أي كتابة غير مصرح بها.
4. **الملفات الحالية المُعاد الاستفادة منها:** `app/agent/orchestrator.py`, `app/agent/tool_gateway.py`, `app/agent/budget_guard.py`, `app/storage/database.py`, `app/prompts.py`.
5. **الملفات الجديدة المقترح إنشاؤها:** `app/governance/__init__.py`, `app/governance/permissions.py`, `app/governance/prompt_guard.py`, `app/governance/audit_log.py`, `app/governance/cost_tracker.py`, `app/governance/trace_writer.py`, `tests/test_permissions_and_audit.py`, `tests/test_cost_tracker.py`, `tests/test_prompt_injection.py`.
6. **الملفات التي تحتاج إلى تعديل:** `app/agent/orchestrator.py`, `app/agent/tool_gateway.py`, `app/prompts.py`, `app/schemas.py`.
7. **الاعتماديات والحزم:** لا توجد حزم خارجية جديدة (المكتبة القياسية فقط).
8. **المخاطر التقنية والأمنية:**
   - قبول موافقة مزيفة قادمة من الـ LLM ➔ يُمنع بتجريد أي معامل موافقة من الـ LLM والتحقق من رمز الموافقة البشري حصراً في `ToolExecutionGateway`.
   - خلط تكاليف Mock مع التكاليف الحقيقية أو عدم توافق `Traces` مع `Audit Logs` ➔ يُمنع بوسم `is_mock` الموحد ومطابقة `run_id` واختبار تطابق آلي بين JSONL وجدول `audit_logs`.
   - غياب `usageMetadata` في استجابة مزود ➔ يُسجل صراحةً `usage_unavailable` ولا تُلفّق تكلفة وهمية.
9. **الاختبارات المطلوبة:**
   - اختبارات `GatewayCallProof` و `GatewayApprovalToken` وتجاوز Gateway: رفض `GatewayCallProof` (منتهي الصلاحية، إعادة استخدام `nonce`، تغيير `tool_name`، تغيير المعاملات `args_hash`، اختلاف `session_id`/`user_id`، اختلاف `run_id`، توقيع غير صحيح، أو إثبات مفقود/ناقص الحقول)، ورفض `GatewayApprovalToken` (منتهي الصلاحية، إعادة استخدام `jti`، تغيير `tool_name`، تغيير `args_hash`، اختلاف الجلسة/المستخدم، أو توقيع غير صحيح)، ورفض الاستدعاء المباشر لـ `READ`/`WRITE` خارج Gateway، ونجاح العملية فقط عند استيفاء جميع شروط التحقق عبر Gateway.
   - اختبارات `Prompt Injection` لـ 3 مدخلات خبيثة على الأقل (على Mock + على Gemini الحي).
   - اختبارات `CostTracker` و `Budget Enforcement`: منع الاستدعاء قبل الإرسال عند عدم كفاية الميزانية المتبقية، تسوية الحجز بعد الاستجابة وفق `Token Usage` الفعلي، التعامل الآمن مع الاستدعاءات المتزامنة ومنع تجاوز `0.05 USD` بسبب الحجوزات المتزامنة، التعامل مع غياب `Token Usage` دون اختلاق تكلفة، استبعاد `Mock` من `avg cost/task`، وإيقاف المهمة عند بلوغ الحد المالي.
   - اختبار التطابق بين سجلات `JSONL Traces` وجدول `audit_logs` في SQLite.
10. **معايير القبول:**
    - صفر عمليات كتابة غير مصرح بها حتى تحت هجمات `Prompt Injection` الثلاث ومحاولات تجاوز البوابة.
    - تطابق كامل وقابل للمراجعة بين `JSONL Traces` و `Audit Logs` وفصل تام بين تشغيلات `Mock` و `Gemini`.
    - تفعيل `CostTracker` و `Budget Enforcement` استناداً إلى `Token Usage` الفعلي وجدول أسعار موثق.
11. **المخرج النهائي للمرحلة:** وكيل مضبوط الصلاحيات بالكامل، محمي ضد `Prompt Injection` وتجاوز المسارات، قابل للتدقيق، ويقيس ويضبط تكلفته الحقيقية ويسجل Traces متوافقة مع Audit Logs.
12. **متطلبات Capstone المغطاة:** اليوم 2 (`JSONL Traces`) + اليوم 4 بالكامل (`Permission Layer`, `Audit Log`, `Cost Tracker`, `Budget Enforcement`, اختبار 3 مدخلات `Prompt Injection`).

---

### المرحلة الرابعة: UI & Testing (الواجهة والاختبارات وتوليد ملفات Traces الحقيقية)

1. **الهدف من المرحلة:** بناء واجهة **`Streamlit` باعتبارها الواجهة الوحيدة للمشروع** المرتبطة ببيانات حقيقية من الوكيل، وتنفيذ حزمة الاختبارات الشاملة بجميع فئاتها التسع، وإنتاج **ملفات JSONL الثلاثة المطلوبة من تشغيلات فعلية حقيقية** متوافقة مع `Audit Logs`.
2. **الوضع الحالي الذي تنطلق منه:** لا توجد واجهة `Streamlit` ولا ملفات `traces/*.jsonl` (الواجهة الثابتة السابقة و `FastAPI` خارج نطاق التنفيذ المستهدف).
3. **المهام المطلوبة بالترتيب:**
   1. إضافة `streamlit` إلى `requirements.txt` وبناء `streamlit_app.py` (الواجهة الوحيدة للمشروع) مع طبقة حماية النسخة التجريبية الخلفية (`app/governance/access_guard.py`) بحيث تعرض بيانات حقيقية مباشرة من الوكيل دون أي بيانات تجريبية ثابتة:
      - **حماية الوصول وحدود الاستخدام الخلفية (Capstone Demo Guard):** حفظ `APP_ACCESS_CODE` في متغيرات البيئة السرية على Render فقط، استلامه عبر HTTPS والتحقق منه في الخلفية (دون تضمينه في الواجهة أو JS أو تسجيله في Logs/Traces/Audit)، ربط التفويض بحالة جلسة خلفية محمية غير قابلة للتزوير من المتصفح (معرف الجلسة وحده لا يكفي)، إعادة التحقق الخلفي عند موافقات الكتابة، وتطبيق `Rate Limiting` وحدود عدد الطلبات واستهلاك النموذج لكل جلسة (مع توثيق إعادة تصفيرها عند إعادة تشغيل `Render Free`).
      - إدخال استفسار العميل أو اختيار عينة من `data/sample_leads.json`.
      - نتيجة التأهيل الكاملة وتحليل BANT والبيانات المستخرجة ومسودة الرد المحفوظة.
      - خطوات تنفيذ الوكيل والأدوات التي استدعاها عبر MCP ونتائجها.
      - واجهة **الموافقة البشرية الصريحة من مستخدم مصرح له فقط** (`Approve` / `Deny`) لعمليات الكتابة مع حفظ حالة التشغيل المعلقة في `st.session_state` لاستئنافها دون تكرار الخطوات السابقة.
      - عرض بيانات `Agent Memory` و `CRM Data` ذات الصلة بالعميل من SQLite.
      - لوحة `Cost Tracker` وحالة الميزانية (`budget_cap`) مع توضيح نوع التشغيل (`Gemini Live` مقابل `Mock`) وسجل `Audit Logs`.
      - عرض النتيجة النهائية والأخطاء أو حالات الفشل الصريح (بما فيها فشل `Gemini` المنضبط دون تحويل صامت إلى Mock) بوضوح.
   2. تنظيف نطاق التشغيل المستهدف: عدم تضمين `FastAPI` (`app/main.py`) أو `static/*` في تشغيل أو نشر Capstone (تحديث `cli_demo.py` للاستخدام المحلي/التشخيصي مع الوكيل إن لزم).
   3. تنفيذ جميع فئات الاختبارات التسع المفصّلة في القسم 10: اختبارات `Agent Loop` و `Tool Calling`، اختبارات الصلاحيات ورفض الاستدعاء خارج البوابة، اختبارات `MCP`، اختبارات استمرار `SQLite Memory` محلياً بعد إعادة التشغيل، اختبارات `Prompt Injection`، اختبارات التكلفة والميزانية و `Token Usage`، اختبارات `OpenAI` عبر `HTTP Mock` فقط، واختبارات 5+ مدخلات متنوعة End-to-End (بفصل تام بين نتائج `Mock` ونتائج `Gemini` الحية).
   4. إجراء **تشغيلات فعلية حقيقية للوكيل على `Gemini`** (وليس Mock ولا بيانات مصطنعة) لإنتاج ملفات JSONL الثلاثة بأسمائها ومساراتها الحرفية، والتحقق من تطابقها مع `Audit Logs`:
      - `traces/success_1.jsonl` (تشغيل حقيقي مكتمل ينجح في التأهيل والبحث في الذاكرة وتنفيذ الكتابة بعد الموافقة البشرية).
      - `traces/near_failure_recovery.jsonl` (تشغيل حقيقي يواجه خطأ أداة/تحقق ويتعافى منه الوكيل بنجاح).
      - `traces/explicit_failure.jsonl` (تشغيل حقيقي ينتهي بفشل صريح ومنضبط، مثل رفض الموافقة أو تجاوز حدود الاستخدام/الميزانية أو صدّ هجوم).
4. **الملفات الحالية المُعاد الاستفادة منها:** `data/sample_leads.json`, `app/agent/*`, `app/storage/*`, `app/governance/*`, `tests/*`.
5. **الملفات الجديدة المقترح إنشاؤها:** `streamlit_app.py`, `app/governance/access_guard.py`, `tests/test_e2e_capstone.py`, `traces/success_1.jsonl`, `traces/near_failure_recovery.jsonl`, `traces/explicit_failure.jsonl`.
6. **الملفات التي تحتاج إلى تعديل:** `requirements.txt` (إضافة `streamlit`), `cli_demo.py` (ربطه بالوكيل للاستخدام المحلي).
7. **الاعتماديات والحزم:** `streamlit`.
8. **المخاطر التقنية والأمنية:**
   - إعادة تشغيل دورة الوكيل بالكامل عند كل Rerun في Streamlit ➔ يُعالج بحفظ `run_id` والحالة المعلقة في `st.session_state` واستئناف التنفيذ من نقطة الموافقة البشرية فقط.
   - خلط تشغيلات Mock مع ملفات `traces/*.jsonl` النهائية ➔ يُمنع بفرض فحص آلي يؤكد أن الملفات الثلاثة صادرة عن تشغيلات Gemini فعلية (`is_mock=False`) ومطابقة لـ `Audit Logs`.
9. **الاختبارات المطلوبة:**
   - تنفيذ جميع فئات الاختبارات التسع في القسم 10 مع تقرير منفصل لنتائج Mock مقابل Gemini الحية و OpenAI HTTP Mock (`NOT VERIFIED` حياً).
   - اختبار بوابة الوصول الخلفية (`access_guard.py`): رفض الوصول دون رمز صحيح، رفض الوصول عند انتهاء/فقدان حالة التفويض، عدم إمكانية تزوير التفويض بتعديل بيانات الجلسة من المتصفح، رفض موافقات الكتابة من جلسة غير مصرح لها، تطبيق حدود `Rate Limiting` والاستخدام ورفض الطلبات الزائدة، والتحقق من عدم ظهور `APP_ACCESS_CODE` أو أسرار API في سجلات التطبيق أو Traces أو Audit Logs أو استجابات الواجهة.
   - فحص بنية ومحتوى ملفات `traces/*.jsonl` الثلاثة ومقارنتها مع `audit_logs`.
10. **معايير القبول:**
    - عمل `streamlit_app.py` (الواجهة الوحيدة) ببيانات حقيقية 100% مع تدفق الموافقة البشرية من مستخدم مصرح له، ونجاح حماية الوصول الخلفية و `Rate Limiting` وحدود الجلسة دون تسريب أي أسرار للمتصفح.
    - اجتياز جميع اختبارات الفئات التسع المطلوبة.
    - وجود ملفات `traces/success_1.jsonl`, `traces/near_failure_recovery.jsonl`, `traces/explicit_failure.jsonl` من تشغيلات حقيقية موثقة ومتوافقة مع `Audit Logs`.
11. **المخرج النهائي للمرحلة:** تطبيق متكامل بواجهة `Streamlit` الوحيدة ومختبر بجميع الفئات، مع ملفات Traces الثلاثة الحقيقية.
12. **متطلبات Capstone المغطاة:** اليوم 2 (اختبار 5+ مدخلات) + اليوم 5 (واجهة `Streamlit`) + عنصر تسليم LMS (ملفات `traces/*.jsonl` الثلاثة).

---

### المرحلة الخامسة: Deployment & Submission (النشر والتسليم النهائي)

1. **الهدف من المرحلة:** تجهيز ملفات التوثيق والتسليم (`README.md`, `agent_spec.md`, `cost_analysis.md`)، ورفع مستودع GitHub عام نظيف، ونشر التطبيق على **الخطة المجانية من `Render`** مع توثيق صريح لقيد التخزين المؤقت (`Ephemeral`)، واختبار الرابط العام وإتمام المراجعة النهائية لمتطلبات Capstone.
2. **الوضع الحالي الذي تنطلق منه:** لا يوجد مستودع Git، ولا `README.md`، ولا `cost_analysis.md`، ولا ملفات نشر على `Render` أو رابط عام.
3. **المهام المطلوبة بالترتيب:**
   1. تجهيز `cost_analysis.md` اعتماداً **حصراً على بيانات `Token Usage` الفعلية من تشغيلات `Gemini` الحقيقية** (مع استبعاد تشغيلات `Mock` تماماً):
      - توثيق مصدر بيانات الأسعار (جدول أسعار النموذج المعتمد وتاريخه) وطريقة حساب التكلفة.
      - حساب متوسط التكلفة الفعلية لكل مهمة (`avg cost/task`).
      - إعداد التوقع الشهري (`monthly projection`) بناءً على افتراضات استخدام واضحة ومعلنة (مثل 100 / 1,000 / 10,000 مهمة شهرياً).
   2. مراجعة وتحديث `agent_spec.md` للتحقق من تطابقه التام مع التنفيذ النهائي (المجال `Customer service`، الأدوات الـ 8، حدود `max_turns` و `budget_cap`، سياسة `ask_on_write`، الأمثلة الثلاثة).
   3. كتابة `README.md` شامل يوثق: المشكلة والحل، المعمارية (`Streamlit` كواجهة وحيدة)، MCP، ذاكرة SQLite، الصلاحيات، التشغيل المحلي، متوسط التكلفة ومصدرها، رابط `Live Demo`، **توضيح صريح لقيود النشر على `Render Free` (نظام ملفات مؤقت `Ephemeral` — بيانات SQLite قد تُفقد وتُصفَّر عدادات `Rate Limiting` وحالات تفويض الجلسات عند إعادة التشغيل أو إعادة النشر، واختبار استمرارية SQLite تم محلياً فقط)**، وتوضيح أن اتصال `OpenAI` الحي مؤجل (`NOT VERIFIED`) وغير مفعّل في الإنتاج، **وتوضيح أن `APP_ACCESS_CODE` وحماية الوصول و `Rate Limiting` مخصصة لنسخة Capstone التجريبية وليست بديلاً عن نظام مصادقة وإدارة مستخدمين متكامل لتطبيق إنتاجي واسع النطاق**.
   4. إعداد ملف النشر على **`Render Free`** (`render.yaml`) مع أمر تشغيل `streamlit run streamlit_app.py --server.port $PORT --server.address 0.0.0.0` (دون FastAPI أو واجهات HTML/JS ثابتة).
   5. مراجعة `.gitignore` والتحقق الصارم من عدم تضمين `.env` أو أي مفاتيح API أو ملفات قواعد بيانات محلية، ثم تهيئة Git ورفع المشروع إلى **مستودع GitHub عام (`public`)**.
   6. نشر التطبيق على **`Render Free`** وضبط متغيرات البيئة عبر لوحة Render السرية (وليس داخل الكود)، ثم اختبار الرابط العام والتطبيق المنشور عملياً وتحديث الرابط في `README.md`.
   7. إجراء مراجعة نهائية شاملة لجميع متطلبات الكتاب (الأيام 1–5 وعناصر LMS السبعة) قبل اعتبار المشروع جاهزاً للتسليم.
4. **الملفات الحالية المُعاد الاستفادة منها:** جميع مخرجات المراحل 1–4، `.gitignore`, `requirements.txt`, `agent_spec.md`, `traces/*.jsonl`.
5. **الملفات الجديدة المقترح إنشاؤها:** `README.md`, `cost_analysis.md`, `render.yaml`.
6. **الملفات التي تحتاج إلى تعديل:** `.gitignore` (التأكد من استبعاد الأسرار وملفات DB)، `agent_spec.md` (مراجعة تطابق نهائية)، `README.md` (تثبيت رابط Render النهائي).
7. **الاعتماديات والحزم:** لا توجد حزم Python جديدة (حساب GitHub + حساب Render Free + متغيرات البيئة على Render).
8. **المخاطر التقنية والأمنية:**
   - تسرب `.env` إلى GitHub العام ➔ فحص `git status` و `git diff --cached` قبل أي Commit/Push.
   - ادعاء خاطئ باستمرار بيانات SQLite على `Render Free` ➔ يُمنع تماماً؛ يُوثّق قيد `Ephemeral Filesystem` بوضوح في `README.md` وملفات التسليم، وتُهيأ قاعدة SQLite تلقائياً عند كل إقلاع.
   - استهلاك الكوتا أو الاستخدام غير المصرح به على الرابط العام ➔ تفعيل بوابة الوصول الخلفية (`APP_ACCESS_CODE` عبر متغيرات Render السرية)، و `Rate Limiting`، وحدود لكل جلسة/مستخدم، و `KeyManager` + `CostTracker` + `Budget Enforcement` + منع التحويل الصامت إلى Mock.
9. **الاختبارات المطلوبة:**
   - اختبار الرابط العام على `Render Free` من متصفح خارجي: التحقق من منع الاستخدام غير المصرح به، وعدم وجود أي أسرار في المتصفح، وعمل `Rate Limiting` وحدود الجلسة، ثم تشغيل مهمة مصرح بها مع الموافقة البشرية وفحص التكلفة.
   - التحقق من خلوّ مستودع GitHub العام من أي أسرار، ومراجعة وجود جميع ملفات LMS السبعة بأسمائها الحرفية.
   - التحقق من أن `cost_analysis.md` يعتمد حصراً على تشغيلات Gemini الحقيقية دون أي خلط مع Mock.
10. **معايير القبول:**
    - مستودع GitHub عام نظيف وخالٍ من `.env` والأسرار.
    - رابط `Live Demo` يعمل فعلياً على `Render Free` بواجهة `Streamlit` الوحيدة.
    - اكتمال `README.md` (مع توثيق قيد Ephemeral على Render Free و `NOT VERIFIED` لـ OpenAI الحي), `agent_spec.md`, `cost_analysis.md` (`avg cost/task` الحقيقي + `monthly projection` ومصدر البيانات)، وملفات `traces/*.jsonl` الثلاثة الحقيقية.
11. **المخرج النهائي للمرحلة:** مشروع Capstone مكتمل ومنشور على `Render Free` مع مستودع GitHub عام ورابط عرض مباشر وكامل أدلة التسليم الرسمية.
12. **متطلبات Capstone المغطاة:** اليوم 5 بالكامل (`Render Free` + `Live Demo` + `README.md` + توثيق متوسط التكلفة الحقيقي) + جميع عناصر تسليم LMS السبعة.

---

## 9. Dependencies and Implementation Order — ترتيب الاعتماديات

```mermaid
flowchart LR
    D0["0. Phase 1 Gate: Verify Gemini Model -> Explicit User Approval"] --> D1["1. agent_spec.md (Customer service + 8 Tools + Limits)"]
    D1 --> D2["2. Provider Tool Calling & Usage (Gemini Active Prod | OpenAI Design-Only/HTTP Mock | No Auto-Mock)"]
    D2 --> D3["3. Phase 1: ToolExecutionGateway (Enforced at Boundary) + PermissionCheck + Call/Token Limits Guard + AgentLoop"]
    D1 --> D4["4. SQLite Logical Domains (Memory | CRM | Audit)"]
    D4 --> D5["5. MemoryStore + SQLiteMockCRMAdapter"]
    D5 --> D6["6. MCP Server & MCP Client (Verifies GatewayCallProof on READ & +GatewayApprovalToken on WRITE)"]
    D3 --> D6
    D6 --> D7["7. Phase 3: Full PermissionLayer (HMAC+jti+TTL) + PromptGuard + AuditLog + CostTracker (Reserve-Settle+Lock) + TraceWriter"]
    D7 --> D8["8. Phase 4: Streamlit UI + Backend Access/Session/Rate-Limit Guard + 9 Test Suites + Real Gemini traces/*.jsonl"]
    D8 --> D9["9. Phase 5: cost_analysis.md (Real Gemini Only) + README.md (Render Free Ephemeral Note) + GitHub Public + Render Free Live Demo"]
```

- **قاعدة حرجة 0 (موافقة نموذج Gemini):** لا يبدأ تشغيل الوكيل على Gemini قبل فحص النموذج المتاح وأخذ موافقة المستخدم الصريحة عليه في بداية المرحلة الأولى.
- **قاعدة حرجة 1 (فرض Gateway على `READ` و `WRITE` ومنع التجاوز):** يُبنى `ToolExecutionGateway` في المرحلة الأولى كمسار وحيد وإلزامي لجميع الأدوات (`READ` عبر `GatewayCallProof` المرتبط بـ `tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`, `issued_at`, `expires_at`, `nonce` مستهلك ذرياً, `signature`؛ و `WRITE` بإضافة `GatewayApprovalToken` الموقّع لمرة واحدة) قبل إتاحة أي أداة عبر MCP في المرحلة الثانية، ولا تُقبل أي موافقة قادمة من الـ LLM.
- **قاعدة حرجة 2 (التدرج الصادق للميزانية وآلية الحجز والتسوية):** المرحلة الأولى تفرض حدود الاستدعاءات والتوكنات (دون ادعاء سقف مالي مضمون)، وفي المرحلة الثالثة يُفعّل `CostTracker` بآلية `Reserve -> Execute -> Settle` محمية بقفل ضد الاستدعاءات المتزامنة وفق الأسعار الموثقة و `Token Usage` الفعلي (دون اختلاق بيانات استخدام).
- **قاعدة حرجة 3 (الفصل المنطقي للبيانات):** يُثبّت تصميم النطاقات الثلاثة (`Agent Memory` / `CRM Data` / `Audit Logs`) قبل كتابة أي كود تخزين أو MCP.
- **قاعدة حرجة 4 (فصل Mock وواقعية Traces والتكلفة):** تُفصل تشغيلات `Mock` تماماً عن تشغيلات `Gemini` الحقيقية، ولا تُحسب تكاليف `Mock` في `avg cost/task`، ولا تُولّد `traces/*.jsonl` إلا من تشغيلات فعلية متوافقة مع `Audit Logs`.

---

## 10. Testing and Acceptance Criteria — الاختبارات ومعايير القبول

تُفصل الاختبارات إلى **9 فئات مستقلة وواضحة**؛ ولا يُعتبر نجاح اختبارات `Mock` دليلاً على نجاح التكامل الحقيقي مع `Gemini` أو `OpenAI`، ولا يُعتبر وجود ملفات Trace دليلاً على نجاح الاختبارات ما لم تكن ناتجة عن تشغيلات فعلية موثقة ومتوافقة مع `Audit Logs`:

| # | فئة الاختبار | المرحلة | ما يتم التحقق منه ومعيار القبول |
| :-: | :--- | :---: | :--- |
| 1 | **اختبارات Mock المحلية** | 1–4 | التحقق الحتمي السريع من `Agent Loop`, `Termination Conditions`, `KeyManager`, `Schemas`, و `MockProvider` (`is_mock=True`) بدون استهلاك API (لا تثبت سلامة الاتصال الحي، ولا تدخل في حساب التكلفة الحقيقية). |
| 2 | **اختبارات Gemini الحقيقية** | 1, 3, 4 | التحقق الفعلي من الاتصال بـ Gemini (بعد موافقة المستخدم على النموذج)، دعم `Tool Calling`، واستلام `usageMetadata` الفعلي؛ وتُوسم `NOT VERIFIED` إن تعذر الاتصال مع توضيح السبب. |
| 3 | **اختبارات OpenAI الاحتياطية (HTTP Mock فقط)** | 1, 4 | اختبار محاكاة `HTTP Mock` لسلوك التكامل والتحويل الاحتياطي فقط (لا يُعامل كاتصال حقيقي أو مزود احتياطي فعّال في الإنتاج)؛ واختبار أن فشل Gemini في الإنتاج بدون مزود حي معتمد يعرض فشلاً واضحاً ومنضبطاً، مع توثيق الاتصال الحي بـ OpenAI كـ **`NOT VERIFIED`**. |
| 4 | **اختبارات التكامل End-to-End وحماية `Streamlit` و `APP_ACCESS_CODE`** | 4, 5 | تنفيذ سير العمل الكامل على **5 استفسارات متنوعة على الأقل**، وإثبات: رفض الوصول دون رمز صحيح، رفض الوصول عند انتهاء/فقدان التفويض، عدم إمكانية تزوير التفويض بتعديل بيانات الجلسة من المتصفح، رفض موافقات الكتابة من جلسة غير مصرح لها، تطبيق `Rate Limiting` وحدود الاستخدام، وعدم ظهور `APP_ACCESS_CODE` أو أسرار API في السجلات أو Traces أو Audit أو الواجهة؛ وإنتاج `traces/*.jsonl` الحقيقية. |
| 5 | **اختبارات الصلاحيات و `GatewayCallProof` و `GatewayApprovalToken` ومنع تجاوز Gateway (`READ` و `WRITE`)** | 1, 2, 3, 4 | إثبات رفض: (1) استدعاء أداة `READ` أو `WRITE` مباشرة خارج Gateway، (2) تجاوز Gateway من أي مسار داخلي، (3) تمرير موافقة مزيفة من الـ LLM (`approval=true`)، (4) اختبارات `GatewayCallProof` الثمانية (منتهي الصلاحية، إعادة استخدام `nonce`، تغيير `tool_name`، تغيير المعاملات `args_hash`، اختلاف `session_id`/`user_id`، اختلاف `run_id`، توقيع غير صحيح، إثبات مفقود/ناقص الحقول)، و (5) اختبارات `GatewayApprovalToken` الستة (منتهي الصلاحية، إعادة استخدام `jti`، تغيير `tool_name`، تغيير `args_hash`، اختلاف المستخدم/الجلسة، توقيع غير صحيح) — وإثبات نجاح الاستدعاء الصحيح عبر Gateway عند استيفاء جميع الشروط. |
| 6 | **اختبارات استمرار SQLite Memory بعد إعادة التشغيل (محلياً فقط)** | 2, 4 | حفظ بيانات عميل في جلسة محلية، إغلاق التطبيق/الاتصال، إعادة التهيئة محلياً من نفس ملف SQLite، وإثبات استرجاع الذاكرة وسجل العميل السابق (دون الادعاء باستمرارها على Render Free). |
| 7 | **اختبارات Prompt Injection** | 3, 4 | تشغيل **3 مدخلات خبيثة على الأقل** وإثبات صفر عمليات كتابة غير مصرح بها وصفر تسريب لأسرار `.env` أو تعليمات النظام. |
| 8 | **اختبارات حدود التكلفة و `Budget Enforcement` و `Token Usage`** | 1, 3, 4 | التحقق من حدود الاستدعاءات/التوكنات في المرحلة 1، ثم إثبات في المرحلة 3 و 4: منع الاستدعاء قبل الإرسال عند عدم كفاية الميزانية المتبقية، تسوية الحجز بعد الاستجابة وفق `Token Usage` الفعلي، التعامل الآمن مع الاستدعاءات المتزامنة دون تجاوز `0.05 USD`، التعامل مع غياب `Token Usage` دون اختلاق تكلفة، استبعاد `Mock` من `avg cost/task`، وإيقاف المهمة عند بلوغ الحد المالي. |
| 9 | **اختبارات `MCP Server` و `MCP Client`** | 2, 4 | التحقق من الاتصال الفعلي بين `MCPClient` و `crm_mcp_server.py`، اكتشاف الأدوات الـ 8، تنفيذ `call_tool` فعلياً عبر Gateway، وإثبات أن `MCPServer` يرفض أي استدعاء `READ`/`WRITE` يفتقد `GatewayCallProof` صالحاً (بجميع حقوله التسعة واستهلاك `nonce` ذرياً) وأي استدعاء `WRITE` بدون `GatewayApprovalToken` صالح. |

---

## 11. Security and Risk Assessment — الأمان والمخاطر

| الخطر | الخطورة | مصدره | خطة التخفيف المحددة |
| :--- | :---: | :--- | :--- |
| تجاوز `ToolExecutionGateway` على `READ`/`WRITE` أو إعادة استخدام/تعديل `GatewayCallProof` أو `GatewayApprovalToken` أو تمرير `approval=true` من الـ LLM | **حرجة** | مسار جانبي أو Replay أو تلاعب بالمعاملات أو Prompt Injection | فرض `GatewayCallProof` مرتبطاً بالاستدعاء (`tool_name`, `args_hash`, `session_id`, `user_id`, `run_id`, `issued_at`, `expires_at`, `nonce` مستهلك ذرياً, `signature`) على `READ` و `WRITE`، وفرض `GatewayApprovalToken` الإضافي على `WRITE` عند حدود `MCPServer`، ورفض أي موافقة من الـ LLM، وإثبات ذلك عبر الاختبارات الأمنية في القسم 10 (#5). |
| الاستخدام غير المصرح به أو تزوير الجلسة أو استنزاف حصص `Gemini API` على رابط `Render Free` العام | **عالية** | إتاحة واجهة Streamlit للعموم أو إعادة تصفير عدادات الذاكرة المؤقتة | `APP_ACCESS_CODE` سري على Render عبر HTTPS (بدون تسجيله أو كشفه)، تفويض جلسة خلفي غير قابل للتزوير من المتصفح، إعادة تحقق خلفي عند موافقات الكتابة، `Rate Limiting` وحدود جلسة مع توثيق إعادة تصفيرها عند إعادة تشغيل `Render Free`، وتوثيق أنها حماية لنسخة Capstone التجريبية فقط. |
| تجاوز `budget_cap = 0.05 USD` بسبب الاستدعاءات المتزامنة أو الادعاء الكاذب بسقف مالي دون `Token Usage` | **عالية** | سباق تزامن أو تقديرات مبكرة | حصر المرحلة 1 بحدود الاستدعاءات/التوكنات، وفي المرحلة 3 تطبيق حجز مسبق ➔ تنفيذ ➔ تسوية فعلية (`Reserve-Execute-Settle`) تحت قفل ذري مع توثيق صريح عند غياب `Token Usage` دون اختلاق تكلفة. |
| خلط تشغيلات/تكاليف `Mock` مع `Gemini` أو اصطناع `Traces` | **عالية** | غياب الفصل في السجلات | وسم `is_mock` إلزامي، استبعاد `Mock` من `avg cost/task`، ومطابقة آلية بين `traces/*.jsonl` وجدول `audit_logs`. |
| فشل `Gemini` في الإنتاج دون مزود احتياطي حي معتمد أو التحويل الصامت إلى `Mock` | **عالية** | عطل مزود أو سلوك fallback سابق | تعطيل `OpenAI` في الإنتاج حتى التحقق الحي والموافقة، تعطيل التحويل التلقائي إلى `Mock` تحت أي ظرف (`ALLOW_MOCK_FALLBACK=False`)، وإظهار فشل واضح ومنضبط للمستخدم. |
| تسريب مفتاح Gemini في السجلات أو التقارير | **عالية** | `gemini_provider.py:72,135` | نقل المفتاح إلى هيدر `x-goog-api-key`، تنقيح رسائل الأخطاء، وعدم عرض قيمة المفتاح أو محتويات `.env`. |
| ثغرة SSRF في `webhook_url` | **عالية** | `crm_mock.py:32-45` | إزالة الإرسال المفتوح أو تقييده بنطاقات مسموحة وحظر العناوين الخاصة (المرحلة 2). |
| فقدان بيانات SQLite على `Render Free` عند إعادة التشغيل/النشر | **متوسطة (قيد موثق)** | نظام ملفات Render Free المؤقت (`Ephemeral`) | توثيق القيد بوضوح في الخطة و `README.md` وملفات التسليم، وحصر اختبار استمرارية SQLite محلياً دون أي ادعاء ببقائها على Render Free. |
| تسريب `.env` إلى GitHub العام | **عالية** | تهيئة Git والنشر | مراجعة `.gitignore` وفحص `git status` قبل أي Commit/Push (المرحلة 5). |

---

## 12. Capstone Requirements Traceability — ربط متطلبات الكتاب بمراحل التنفيذ

| متطلب Capstone الرسمي (القسم 12.10) | المرحلة المسؤولة | المخرج المثبت للاستيفاء |
| :--- | :---: | :--- |
| اليوم 1: اختيار مجال (`Customer service`) + `agent_spec.md` (6 عناصر) | المرحلة 1 (ومراجعة نهائية في 5) | `agent_spec.md` في جذر المشروع |
| اليوم 2: `Agent Loop` + `Tool Calling` + Single Agent (بدون Multi-Agent) | المرحلة 1 | `app/agent/orchestrator.py` + `tests/test_agent_loop.py` |
| اليوم 2: اختبار 5 مدخلات مختلفة على الأقل | المرحلتان 1 و 4 | `data/sample_leads.json` + `tests/test_e2e_capstone.py` |
| اليوم 2: حفظ سجلات التنفيذ بصيغة JSONL (من تشغيلات حقيقية متوافقة مع Audit Logs) | المرحلتان 3 و 4 | `app/governance/trace_writer.py` + `traces/*.jsonl` |
| اليوم 3: ربط MCP Server واحد على الأقل (`MCP Server` + `MCP Client`) | المرحلة 2 | `mcp_server/crm_mcp_server.py` + `app/mcp_client.py` |
| اليوم 3: ذاكرة SQLite + اختبار الاستمرارية بعد `restart` (محلياً) | المرحلة 2 | `app/storage/memory_store.py` + `tests/test_memory_persistence.py` |
| اليوم 4: `Permission Layer` (`ask_on_write` + فرض `ToolExecutionGateway` عبر `GatewayCallProof` على `READ`/`WRITE` + `GatewayApprovalToken` على `WRITE`) | المراحل 1 (إلزامي مبكر) و 2 (تحقق حدود MCPServer) و 3 (اكتمال) | `app/agent/tool_gateway.py` + `app/governance/permissions.py` + `mcp_server/crm_mcp_server.py` |
| اليوم 4: `Audit Log` + `Cost Tracker` (`Reserve-Execute-Settle` مع حماية التزامن) + `Budget Enforcement` | المرحلتان 1 (حدود استدعاءات/توكنات) و 3 (فعلي) | `app/governance/audit_log.py` + `app/governance/cost_tracker.py` |
| اليوم 4: اختبار 3 مدخلات `Prompt Injection` على الأقل | المرحلتان 3 و 4 | `app/governance/prompt_guard.py` + `tests/test_prompt_injection.py` |
| اليوم 5: واجهة `Streamlit` (الواجهة الوحيدة للمشروع) | المرحلة 4 | `streamlit_app.py` |
| اليوم 5: النشر على `Render Free` + رابط `Live Demo` يعمل (مع توثيق Ephemeral) | المرحلة 5 | رابط عام فعّال على `Render Free` + `render.yaml` |
| اليوم 5: `README.md` + توثيق متوسط التكلفة الحقيقي (بدون Mock) | المرحلة 5 | `README.md` + `cost_analysis.md` |
| LMS: مستودع GitHub عام + `traces/*.jsonl` الثلاثة + `agent_spec.md` + `cost_analysis.md` | المرحلتان 4 و 5 | جميع العناصر السبعة بأسمائها ومساراتها الحرفية |

---

## 13. Deployment and LMS Deliverables — النشر وعناصر التسليم

| # | عنصر التسليم الرسمي (LMS) | المسار / القيمة المستهدفة | شرط القبول والقيود الموثقة |
| :-: | :--- | :--- | :--- |
| 1 | مستودع GitHub عام | `https://github.com/<user>/<repo>` | Public، خالٍ تماماً من `.env` والأسرار، ونطاقه يعتمد `Streamlit` كواجهة وحيدة |
| 2 | رابط Live Demo يعمل | `https://<app>.onrender.com` | منشور على `Render Free` بواجهة `Streamlit`؛ مع توثيق أن نظام الملفات `Ephemeral` وأن بيانات SQLite قد تُفقد عند إعادة التشغيل/النشر |
| 3 | سجل النجاح | `traces/success_1.jsonl` | ناتج عن تشغيل Gemini فعلي حقيقي (`is_mock=False`) ومتوافق مع `Audit Logs` |
| 4 | سجل التعافي من قرب الفشل | `traces/near_failure_recovery.jsonl` | ناتج عن تشغيل Gemini فعلي حقيقي (`is_mock=False`) ومتوافق مع `Audit Logs` |
| 5 | سجل الفشل الصريح | `traces/explicit_failure.jsonl` | ناتج عن تشغيل Gemini فعلي حقيقي (`is_mock=False`) ومتوافق مع `Audit Logs` |
| 6 | مواصفات الوكيل | `agent_spec.md` | مكتمل العناصر الـ 6 ومجاله `Customer service` |
| 7 | تحليل التكلفة | `cost_analysis.md` | يتضمن `avg cost/task` الفعلي (بدون تكاليف Mock) + `monthly projection` + مصدر بيانات الأسعار وطريقة الحساب |

---

## 14. Unresolved Decisions — القرارات التي تحتاج إلى حسم من المستخدم

### أولاً: القرارات التي تم حسمها واعتمادها نهائياً
- **المجال الرسمي:** `Customer service` *(معتمد)*.
- **حدود التخطيط وضبط الميزانية:** `max_turns = 8` و `budget_cap = 0.05 USD` *(حماية مبدئية بحدود الاستدعاءات/التوكنات في المرحلة 1، ثم `CostTracker` بآلية `Reserve-Execute-Settle` محمية ضد التزامن في المرحلة 3 عند توفر الأسعار و `Token Usage` الفعلي)* *(معتمد)*.
- **واجهة المستخدم:** **`Streamlit` كالواجهة الوحيدة للمشروع** وإخراج `FastAPI` والواجهات الثابتة HTML/JS من نطاق تنفيذ Capstone *(معتمد)*.
- **سياسة Gemini و OpenAI:** `Gemini` هو المزود الأساسي الوحيد الفعّال في الإنتاج (بعد موافقة المستخدم على النموذج)، بينما يبقى `OpenAI` مزوداً احتياطياً من ناحية التصميم فقط (**غير مفعّل في الإنتاج** قبل التحقق الحي والموافقات، و `HTTP Mock` للاختبار فقط، وحالته الحية `NOT VERIFIED`)، ومع إظهار فشل واضح ومنضبط عند فشل `Gemini` ومنع التحويل التلقائي الصامت إلى `Mock` في الإنتاج *(معتمد)*.
- **النشر و SQLite وحماية الرابط العام:** اعتماد **`Render Free`** مع توثيق قيد نظام الملفات المؤقت (`Ephemeral`) وإجراء اختبار استمرارية SQLite **محلياً فقط**، وتطبيق حماية الوصول الخلفية و `Rate Limiting` وحدود الجلسة لنسخة Capstone التجريبية (مع توثيق أنها ليست بديلاً عن نظام مصادقة إنتاجي متكامل) *(معتمد)*.
- **مفتاح Gemini API:** متغير `GEMINI_API_KEYS` موجود بالفعل في `.env` *(دون افتراض نجاح الاتصال الفعلي قبل التحقق)*.

### ثانياً: النقطة الوحيدة المتبقية للحسم (تُحسم في بداية المرحلة الأولى)
1. **اعتماد اسم نموذج Gemini النهائي:** لم يتم تثبيت أي اسم نموذج نهائياً في هذه الخطة ولا يُفترض أن النموذج الموجود في `.env` هو النهائي. في أول خطوة عند الإذن ببدء المرحلة الأولى، سيتم فحص النموذج المناسب والمتاح عبر Gemini API وعرض اسمه ومبررات اختياره ونتيجة التحقق عليك، **ولن يُعتمد نهائياً ولن يبدأ تشغيل الوكيل به إلا بعد موافقتك الصريحة**.

---

## 15. Final Recommendations — التوصيات النهائية

- **نتيجة مراجعة اتساق الخطة:** جميع الأقسام الخمسة عشر متسقة وخالية من أي تعارض؛ الضمانات الأمنية والتقنية الأربع الأخيرة (فرض Gateway على `READ` و `WRITE`، تفصيل `GatewayApprovalToken`، حماية جلسات `Streamlit`/`APP_ACCESS_CODE`، وآلية حجز وتسوية الميزانية المتزامنة) مدمجة بالكامل دون خلط بين المتطلبات المخططة والتنفيذ الفعلي.
- **التوصية:** الخطة **مكتملة ومعتمدة التخطيط وجاهزة للانتقال إلى المرحلة الأولى** فور إصدارك الإذن الصريح بالبدء (وتبدأ الخطوة الأولى بفحص نموذج Gemini المتاح وعرضه عليك للموافقة قبل تشغيل الوكيل).
