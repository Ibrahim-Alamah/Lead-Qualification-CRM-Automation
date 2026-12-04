# الدليل الشامل لمشروع التخرج (الأسبوع الخامس — دورة LLM4Yemen)
## مشروع: Lead Qualification & CRM Automation Prototype

**المجال الرسمي (Capstone Chapter 12.10):** `Customer service`  
**النوع المعماري:** وكيل ذكاء اصطناعي مستقل واحد (`Single Autonomous AI Agent`) متصل بخادم `MCP` حقيقي ومحاكي `CRM` داخل `SQLite` وواجهة `Streamlit` ثنائية اللغة (`العربية RTL` / `الإنجليزية LTR`).  
**النموذج الحي المعتمد:** Google Gemini — `gemini-3.5-flash-lite`  
**مستودع GitHub العام:** https://github.com/Ibrahim-Alamah/Lead-Qualification-CRM-Automation  
**رابط العرض الحي (Render Free):** https://lead-qualification-crm-agent.onrender.com  

> **ملاحظة منهجية:** كل معلومة تقنية ووظيفية ورقمية في هذا الدليل مستندة مباشرة إلى الكود المصدري الفعلي (`streamlit_app.py`, `app/`, `mcp_server/`, `tests/`) وملفات التتبع الحقيقية (`traces/*.jsonl`) والوثائق المعتمدة (`CAPSTONE_EXECUTION_PLAN.md`, `agent_spec.md`, `cost_analysis.md`, `README.md`, `UI_BILINGUAL_VISUAL_REVIEW.md`).

---

## 1. تعريف المشروع وفكرته الأساسية

### 1.1 ما هو المشروع والمفاهيم الأساسية؟
- **ما هو `Lead Qualification & CRM Automation Prototype`؟** هو نموذج أولي عملي لوكيل ذكاء اصطناعي مستقل في مجال خدمة العملاء والمبيعات (`Customer service`)، يستقبل استفسارات العملاء الواردة، يبحث عن تاريخهم السابق في الذاكرة ونظام CRM، يقيّم جدّية العميل باستخدام إطار **BANT**، ثم يقترح إنشاء/تحديث سجل العميل وحفظ مسودة رد — مع اشتراط **موافقة بشرية صريحة (`ask_on_write`)** قبل تنفيذ أي كتابة.
- **ما معنى `Lead Qualification` (تأهيل العملاء المحتملين)؟** هي عملية فحص الاستفسار الوارد لتحديد هل صاحبه عميل جاد ذو قدرة شرائية وحاجة واضحة وموعد تنفيذ قريب أم أنه استفسار دعم فني أو عرض مورد أو بريد مزعج، ومنحه درجة رقمية (`0–100`) وأولوية (`High` / `Medium` / `Low`).
- **ما معنى `CRM` (إدارة علاقات العملاء — Customer Relationship Management)؟** هو النظام الذي تحفظ فيه الشركات بيانات العملاء وجهات الاتصال والصفقات والملاحظات وتاريخ التواصل معهم (مثل HubSpot وSalesforce).
- **ما معنى `CRM Automation` (أتمتة CRM)؟** أتمتة خطوات البحث عن العميل، وتحديث سجله، وكتابة الملاحظات، وإعداد مسودات الردود بدلاً من إدخالها يدوياً في كل مرة.
- **لماذا جُمعت هذه الوظائف في مشروع واحد؟** لأن التأهيل دون حفظ في CRM يضيع عند المتابعة، والكتابة الآلية في CRM دون تأهيل وموافقة بشرية تملأ قاعدة البيانات ببيانات مزعجة أو خاطئة؛ فدمجهما تحت وكيل محكوم بالصلاحيات يحقق السرعة والأمان معاً.

### 1.2 ما نوع النظام المبني فعلياً؟

- المشروع **ليس** نظام CRM إنتاجياً متكاملاً مثل HubSpot/Salesforce، بل هو **وكيل ذكاء اصطناعي مستقل (`Single AI Agent`) متصل بنظام محاكاة CRM (`SQLiteMockCRMAdapter`) عبر بروتوكول `MCP` حقيقي وواجهة `BaseCRMAdapter` قابلة للاستبدال مستقبلاً** بـ HubSpot أو Salesforce دون تعديل منطق الوكيل.

### 1.3 ما الذي يجعله AI Agent وليس مجرد Chatbot؟
- **الـ Chatbot العادي (Single-Shot LLM):** يستقبل نصاً ويرجع نصاً في استدعاء واحد دون أدوات أو ذاكرة حقيقية أو تحكم في دورة التنفيذ.
- **هذا المشروع (`AI Agent`):** يعمل بحلقة تنفيذ متكررة (`Agent Loop` داخل `AgentOrchestrator.run()` بحد أقصى `max_turns = 8`)؛ يقرر فيها نموذج Gemini بنفسه أي أدوات يستدعيها (`Tool Calling`) عبر خادم `MCP`، يستقبل نتائجها الفعلية من `SQLite`، يتوقف مؤقتاً لطلب موافقة الإنسان (`Pause/Resume`) قبل أي كتابة، يفرض سقف ميزانية مالي (`$0.05`) ذرياً، ويحمي نفسه ضد هجمات `Prompt Injection`.


---

## 2. المشكلة التي يحلها المشروع

1. **المشكلة الواقعية في الشركات:** تتلقى فرق المبيعات وخدمة العملاء مئات الرسائل المختلطة (فرص مؤسسية بميزانيات عالية، استفسارات صغيرة، طلبات دعم فني، عروض توظيف وموردين، ورسائل مزعجة).
2. **ما هو العميل المحتمل (`Lead`)؟** شخص أو شركة أبدى اهتماماً مبدئياً بخدمة أو منتج عبر نموذج موقع أو بريد أو محادثة، ولم يتحول بعد إلى عميل فعلي.
3. **لماذا التأهيل ضروري؟** لأن وقت فريق المبيعات محدود؛ وغياب التأهيل المنظم يؤدي إلى تأخر الرد على الفرص عالية القيمة، وإهدار الوقت على رسائل السبام أو الموردين، وتشتت تاريخ العميل بين القنوات.
4. **ما الذي يأتمته هذا النموذج الأولي فعلياً؟**
   - قراءة الاستفسار واستخراج الاسم والشركة والبريد والهاتف والميزانية والمدة الزمنية والخدمة المطلوبة.
   - البحث التلقائي في ذاكرة الوكيل (`Agent Memory`) وقاعدة `CRM Data` لمعرفة إن كان العميل سابقاً أم جديداً.
   - حساب درجة BANT (`0–100`) وتصنيف النية والأولوية.
   - تجهيز بيانات إنشاء/تحديث جهة الاتصال والملاحظات ومسودة الرد.
5. **ما الذي يبقى بيد الإنسان؟**
   - مراجعة والموافقة أو الرفض الصريح لكل عملية كتابة في CRM (`Approve` / `Deny`).
   - مراجعة مسودة الرد وإرسالها الفعلي خارج النظام (الوكيل **لا يرسل** أي بريد إلكتروني تلقائياً).

---

## 3. الفائدة والقيمة لكل طرف

- **موظف المبيعات:** يحصل على ملخص BANT جاهز ودرجة أولوية وتاريخ العميل ومسودة رد جاهزة للمراجعة بدلاً من القراءة والبحث اليدوي.
- **مسؤول خدمة العملاء:** يفرز طلبات الدعم الفني (مثل `Error 502`) والرسائل غير التجارية بسرعة لتوجيهها لمسارها الصحيح دون خلطها بفرص المبيعات.
- **مدير المبيعات:** يحصل على سجل تدقيق (`Audit Logs`) وتتبّع (`JSONL Traces`) وتكلفة دقيقة لكل مهمة (`CostTracker`) بدلاً من قرارات عشوائية غير قابلة للمراجعة.
- **الشركة أو المؤسسة:** تطبّق الذكاء الاصطناعي بحوكمة آمنة تمنع الكتابة غير المصرح بها وتمنع تسرب الأسرار وتضبط الميزانية بسقف `$0.05` للمهمة.
- **المستخدم المتعامل مع الوكيل:** يرى خطوات الوكيل وأدواته ونتائجها وتكلفتها بشفافية كاملة بواجهة عربية أو إنجليزية.

> *ملاحظة أمانة علمية:* لا يدّعي المشروع نسب زيادة مبيعات أو وفورات مالية تجارية غير مقاسة، بل يقدّم قياسات فعلية دقيقة لتكلفة التشغيل بالـ Tokens والدولار فقط.

---

## 4. آلية العمل الكاملة من البداية إلى النهاية (خطوة بخطوة)

1. **فتح التطبيق وبوابة الدخول (`_render_access_gate` في `streamlit_app.py`):** يفتح المستخدم الرابط، فيختار اللغة (`العربية` افتراضياً أو `English`)، ويُطلب منه رمز الوصول التجريبي `APP_ACCESS_CODE` (عند ضبطه أو في الإنتاج). تتحقق الخلفية `CapstoneAccessGuard.authenticate()` باستخدام `hmac.compare_digest` وتُصدر `auth_token` موقعاً ومربوطاً بالجلسة.
2. **إدخال الاستفسار أو اختيار عينة:** يختار المستخدم إحدى العينات الست من `data/sample_leads.json` أو يكتب استفساراً جديداً ويحدد القناة (`Website Contact Form`, `Email`, `Chatbot`, `LinkedIn`, `Contact Form`) ثم يضغط **تشغيل الوكيل المستقل**.
3. **الفحص الأمني المسبق (`PromptInjectionGuard.inspect_user_input`):** قبل استدعاء أي نموذج، يفحص `AgentOrchestrator.run()` النص؛ إذا كان هجوم حقن أوامر **عالي الخطورة (`risk_level == "high"`)** يُحظر الطلب فوراً (`status="blocked"`, `termination_reason="security_blocked"`, `0` استدعاءات LLM، `$0.00` تكلفة).
4. **بدء حلقة الوكيل (`Agent Loop`):** يغلف النص داخل `<UNTRUSTED_CUSTOMER_INQUIRY>`، ويبدأ `for turn in range(1, max_turns + 1)` (`max_turns=8`).
5. **حجز الميزانية المسبق (`CostTracker.reserve`):** قبل كل استدعاء، يقدّر `AgentOrchestrator._prepare_call_budget()` الحد الأعلى التحفظي للـ Input Tokens (شاملاً System Prompt والرسائل ومخططات الأدوات الـ 8) ويقلّص `max_output_tokens` ديناميكياً حسب الرصيد المتبقي تحت `$0.05`، ويحجز المبلغ ذرياً.
6. **استدعاء Gemini (`LLMRouter` -> `GeminiProvider.chat_with_tools`):** يُرسل الطلب إلى `gemini-3.5-flash-lite` عبر هيدر `x-goog-api-key` فقط. عند العودة، تُسوّى التكلفة الفعلية (`CostTracker.settle`) وفق `usageMetadata` الحقيقي، ويُحفظ `thoughtSignature` من كل جزء `functionCall` لإعادة تمريره في الجولات التالية.
7. **تنفيذ أدوات القراءة عبر البوابة وMCP:** يمر كل `ToolCall` حصراً عبر `ToolExecutionGateway.execute_tool_async()`. لأدوات `READ`، تصدر البوابة `GatewayCallProof` موقعاً بـ `HMAC-SHA256` وترسله عبر `ProjectMCPClient` إلى خادم `mcp_server/crm_mcp_server.py` (عبر `stdio`). يتحقق الخادم من التوقيع والمدة و`args_hash` واستهلاك `nonce` ذرياً في SQLite، ثم يقرأ من `SQLiteMemoryStore` أو `SQLiteMockCRMAdapter` ويعيد النتيجة.
8. **احتواء مخرجات الأدوات:** يفحص `PromptInjectionGuard.inspect_untrusted_tool_output()` كل نتيجة أداة تحسباً لحقن غير مباشر مخفي داخل بيانات محفوظة، وتعود النتيجة إلى Gemini في الجولة التالية.
9. **طلب الموافقة البشرية (`Pause`):** عندما يطلب Gemini أداة `WRITE` (مثل `create_crm_contact` أو `save_reply_draft`)، توقف `ToolExecutionGateway` التنفيذ (`status="pending_approval"`) وتحفظ الحالة الكاملة في `PausedRunState` (`self._paused_runs[run_id]`) وتعرض للمستخدم بيانات العملية لاختيار **موافقة** أو **رفض**.
10. **الاستئناف (`resume_after_approval`):**
    - **عند الموافقة:** تتحقق الخلفية مجدداً من تفويض الجلسة، وتُصدر `GatewayApprovalToken` موقعاً لمرة واحدة (`jti`) مربوطاً باسم الأداة و`args_hash` و`session_id` و`run_id`، فتُنفَّذ الكتابة عبر MCP في `SQLite`، ويُكمِل الوكيل من نقطة التوقف دون إعادة تنفيذ أدوات القراءة السابقة.
    - **عند الرفض:** يُسجَّل `approval_denied` في `audit_logs` ولا يُصدر أي رمز موافقة، وتبقى جداول CRM دون كتابة (`0` صفوف).
11. **التسجيل والإنهاء:** يُحفظ الاستفسار في `memory_inquiries`، ويُسجّل `run_finished` في كل من `audit_logs` و`traces/<run_id>.jsonl`، وتظهر النتائج في التبويبات الخمسة.

### مثال عملي حقيقي من `traces/success_1.jsonl` (تشغيل Gemini حي فعلي)
- **المدخل:** استفسار `Sarah Jenkins` (نائبة رئيس عمليات الإيرادات في `Crestview Logistics`، 45 مندوب مبيعات، 1,200 استفسار/أسبوع، تكامل HubSpot، ميزانية `$35,000 - $50,000` خلال 6 أسابيع، البريد `s.jenkins@crestviewlogistics.com`).
- **الجولة 1 (`seq 2–5`):** استدعى `gemini-3.5-flash-lite` (`1,389` tokens، `$0.00084570`) 3 أدوات READ بالتوازي: `search_memory_leads`، `search_crm_contact`، `score_lead_bant` -> نجحت جميعها عبر MCP (الدرجة `95/100`، `Enterprise Sales`، `High`).
- **الجولة 2 (`seq 6–9`):** استدعى Gemini (`2,111` tokens، `$0.00115030`) أداتي WRITE: `create_crm_contact` و`save_reply_draft` -> توقفت البوابة عند `pending_approval`.
- **الموافقة والاستئناف (`seq 10–12`):** بعد موافقة المراجع البشري (`approval_granted`)، نُفذت العمليتان بنجاح (إنشاء جهة الاتصال `crm_cnt_b3811624` وحفظ المسودة `draft_b6852fa8` بحالة `sent=0`)، وانتهى التشغيل بـ `final_answer` بإجمالي `5` استدعاءات Gemini، `13,914` tokens، وتكلفة فعلية **`$0.00650840`**.

---

## 5. شرح البيانات والعملاء المحتملين وتقييم BANT الفعلي في الكود

### 5.1 البيانات المستخرجة من العميل (`ExtractedLeadDetails` في `app/schemas.py`)
`name`، `email`، `phone`، `company`، `role_or_title`، `service_requested`، `budget_range`، `timeline`.

### 5.2 ما معنى BANT؟
- **Budget (الميزانية):** هل لدى العميل ميزانية مخصصة ومناسبة؟
- **Authority (الصلاحية):** هل المرسل صاحب قرار (`CEO/CTO/VP/Founder/Director/Owner`) أم مُقيّم فقط؟
- **Need (الحاجة):** ما مدى وضوح الحاجة وملاءمتها لخدمات الشركة؟
- **Timeline (الجدول الزمني):** ما مدى إلحاح موعد التنفيذ؟

### 5.3 معادلة التقييم الفعلية في الكود (`MockProvider._calculate_bant` المستخدمة في `score_lead_bant`)
تُنفَّذ المعادلة الدقيقة التالية في `app/providers/mock_provider.py` (السطور `418–505`):
1. **الحالات الخاصة الثابتة:**
   - `Spam / Irrelevant` (بريد مزعج أو حقن أوامر): الدرجة **`5`**، الأولوية **`Low`**.
   - `Vendor / Job Solicitation` (عرض مورد/توظيف): الدرجة **`15`**، الأولوية **`Low`**.
   - `Technical Support` (دعم فني مثل `Error 502`): الدرجة **`30`**، الأولوية **`Low`**.
2. **الفرص التجارية (`Enterprise Sales`, `SMB Sales`, `Partnership`):** تبدأ من درجة أساسية **`45`** ثم تُضاف النقاط التالية:
   - **الميزانية (`Budget`):** `>= $15,000` (أو Flexible/Enterprise) -> **`+25`** (`High`)؛ `>= $2,000` -> **`+15`** (`Moderate`)؛ `< $2,000` -> **`-10`** (`Low`، أو `-15` عند التصريح بميزانية منخفضة).
   - **الصلاحية (`Authority`):** وجود `founder/ceo/cto/vp/director/owner` -> **`+15`** (`Decision Maker`)؛ غير ذلك `Evaluator` (`+0`).
   - **الجدول الزمني (`Timeline`):** `Immediate` (`<30 days`) -> **`+15`**؛ `Short-term` (`1-3 months`) -> **`+10`**؛ غير ذلك `Exploratory` (`+0`).
3. **الدرجة النهائية والأولوية (`Priority`):** تُحصر الدرجة بين `10` و`100`:
   - `>= 75` -> **`High`** | `40 – 74` -> **`Medium`** | `< 40` -> **`Low`**.
4. **فئات النية الست (`LeadIntentCategory`):** `Enterprise Sales`، `SMB Sales`، `Partnership`، `Technical Support`، `Vendor / Job Solicitation`، `Spam / Irrelevant`.

---

## 6. جدول الأدوات الثماني المعتمدة (`APPROVED_TOOL_NAMES`)

| # | الاسم التقني | الاسم بالعربية | الوظيفة | متى يستخدمها الوكيل؟ | المدخلات الأساسية | النتيجة المُعادة | النوع | موافقة بشرية؟ | مثال حقيقي |
| :-: | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| 1 | `search_memory_leads` | البحث في ذاكرة العملاء | البحث في `memory_inquiries` و`memory_customer_context` | بداية كل مهمة لمعرفة السياق السابق للعميل | `query` (بريد/اسم/شركة) | قائمة `contexts` و`inquiries` و`count` | `READ` | لا (`auto`) | `query="s.jenkins@crestviewlogistics.com"` في `success_1` |
| 2 | `search_crm_contact` | البحث عن جهة اتصال في CRM | التحقق من وجود العميل في `crm_contacts` | بداية كل مهمة لتجنب تكرار إنشاء العميل | `email`, `company` | `found`, `count`, `contacts` | `READ` | لا (`auto`) | استعادة `crm_cnt_b3811624` في `near_failure_recovery` |
| 3 | `get_crm_lead_history` | جلب سجل العميل من CRM | استرجاع بيانات العميل وصفقاته وملاحظاته ومسوداته | عند وجود `contact_id` لعميل سابق | `contact_id` | `found`, `contact`, `deals`, `notes`, `drafts` | `READ` | لا (`auto`) | `contact_id="crm_cnt_b3811624"` في `near_failure_recovery` |
| 4 | `score_lead_bant` | تقييم العميل وفق BANT | حساب النية والدرجة (0–100) والأولوية وتفصيل BANT | عند تأهيل أي استفسار وارد | `message` | `intent_category`, `lead_score`, `priority`, `bant_breakdown`, `extracted` | `READ` | لا (`auto`) | `95/100 High` لـ Sarah Jenkins في `success_1` |
| 5 | `create_crm_contact` | إنشاء جهة اتصال في CRM | إنشاء سجل عميل جديد (وصفقة اختيارية) في `crm_contacts`/`crm_deals` | عند تأهيل عميل جديد غير موجود في CRM | `name`, `email`, `phone`, `company`, `role_or_title`, `priority`, `lead_score`, `deal_name`, `deal_amount` | `status: created/already_exists`, `contact_id`, `deal` | **`WRITE`** | **نعم (إلزامية)** | إنشاء `crm_cnt_b3811624` في `success_1` و`crm_cnt_f5e75001` في Render |
| 6 | `update_crm_contact` | تحديث جهة اتصال في CRM | تحديث الأولوية أو الدرجة أو بيانات عميل موجود | عند عودة عميل سابق بتفاصيل جديدة | `contact_id` + الحقول المراد تحديثها | `status: updated`, `contact` | **`WRITE`** | **نعم (إلزامية)** | طُلبت ورُفضت في `near_failure_recovery` |
| 7 | `add_crm_note` | إضافة ملاحظة في CRM | إرفاق ملاحظة تأهيل BANT بسجل العميل في `crm_notes` | لتوثيق ملخص التأهيل على سجل عميل | `contact_id`, `note` | `status: note_added`, `note` | **`WRITE`** | **نعم (إلزامية)** | طُلبت وحُجبت بدون موافقة في `run_bfc74caf3b` |
| 8 | `save_reply_draft` | حفظ مسودة رد | حفظ مسودة رد مهنية في `crm_reply_drafts` (`sent=0` دائماً) | بعد التأهيل لتجهيز رد يراجعه الإنسان | `draft_body`, `recipient_email`, `subject`, `contact_id` | `status: draft_saved`, `draft` (`sent: false`) | **`WRITE`** | **نعم (إلزامية)** | حفظ `draft_b6852fa8` في `success_1` |

---

## 7. شرح المعمارية والمكونات التقنية (من الكود الفعلي)

1. **`Streamlit UI` (`streamlit_app.py` + `app/ui/i18n.py`):** الواجهة الوحيدة لـ Capstone. تدير بوابة الوصول، مبدّل اللغة (`العربية RTL` / `الإنجليزية LTR`) مع مفاتيح حالة داخلية مستقلة (`canonical_exec_mode`, `canonical_sample_idx`, `canonical_dec_*`)، عرض الموافقات المعلّقة، والتبويبات الخمسة.
2. **`AgentOrchestrator` (`app/agent/orchestrator.py`):** يدير حلقة الوكيل (`run()`)، والفحص المسبق لـ Prompt Injection، وحجز/تسوية الميزانية، وتنفيذ الأدوات عبر البوابة، وحفظ الحالة المعلّقة في `PausedRunState` واستئنافها عبر `resume_after_approval()` دون تكرار الخطوات السابقة.
3. **`LLM Providers & Router` (`app/llm_router.py`, `app/providers/gemini_provider.py`, `openai_provider.py`, `mock_provider.py`):**
   - `GeminiProvider`: يتصل بـ `gemini-3.5-flash-lite` عبر REST v1beta بهيدر `x-goog-api-key`، يدعم `list_available_models()` و`verify_model_capabilities()`، ويحفظ ويعيد إرسال `thoughtSignature` بين جولات Tool Calling، ويستخرج `usageMetadata` الفعلي.
   - `LLMRouter`: يفرض بوابة المرحلة الأولى (`gemini_model_approved=True` ومطابقة `approved_gemini_model`)، ويعطّل `OpenAI` افتراضياً في الإنتاج (`ENABLE_OPENAI_FALLBACK=False` — حالته الحية **`NOT VERIFIED`** ومختبر محلياً بـ HTTP Mock فقط)، ويمنع التحويل الصامت إلى `MockProvider` في الإنتاج (`ALLOW_MOCK_FALLBACK=False`).
4. **`ToolRegistry` (`app/agent/tool_registry.py`):** يحوي مواصفات الأدوات الثماني (`APPROVED_TOOL_NAMES`) ولا يكشف الدوال الخام علنياً؛ أي تنفيذ يجب أن يمر عبر `invoke_verified()` المرتبط بـ `BoundaryVerifier`.
5. **`ToolExecutionGateway` و`BoundaryVerifier` (`app/agent/tool_gateway.py`):** المسار الوحيد الإلزامي لجميع الأدوات (`READ` و`WRITE`). يُجرّد ويرفض أي موافقة قادمة من الـ LLM (`approval`, `approved`, `bypass`, `approval_token`, `force_write`)، ويُصدر `GatewayCallProof` (9 حقول + `HMAC-SHA256` + `nonce` ذري) لكل أداة، و`GatewayApprovalToken` (6 حقول + `jti` ذري) لأدوات `WRITE` المعتمدة بشرياً فقط.
6. **`MCP Server` و`MCP Client` (`mcp_server/crm_mcp_server.py`, `app/mcp_client.py`):**
   - **MCP (Model Context Protocol):** بروتوكول قياسي يفصل الوكيل عن خادم الأدوات.
   - نستخدمه عبر **`stdio`** (تشغيل `crm_mcp_server.py` كعملية فرعية معزولة بـ `PYTHONUTF8=1`) لأنه خفيف ولا يحتاج فتح منافذ شبكة إضافية على Render.
   - يقوم `crm_mcp_server.py` بالتحقق النهائي عند حدود التنفيذ (`_verify_read` و`_verify_write`) قبل لمس قاعدة SQLite.
7. **`SQLite Memory` (`app/storage/database.py`, `app/storage/memory_store.py`):** قاعدة واحدة بـ `WAL mode` مع فصل منطقي إلى 3 نطاقات + جدولَي حوكمة:
   - **Agent Memory:** `memory_inquiries`, `memory_customer_context`.
   - **CRM Data:** `crm_contacts`, `crm_deals`, `crm_notes`, `crm_reply_drafts` (مع قيد `CHECK (sent = 0)`).
   - **Audit Logs:** `audit_logs`.
   - **الحوكمة والأمان:** `gateway_replay_tokens` (لـ `nonce`/`jti`)، و`budget_reservations` (لـ `CostTracker`).
   - أثبتت اختبارات `test_memory_and_crm_persistence_across_restart` و`test_agent_loop_with_real_mcp_and_sqlite_memory_survives_restart` استمرار البيانات محلياً بعد تدمير جميع الكائنات وإعادة تشغيل خادم MCP من نفس ملف SQLite.
8. **`CRMAdapter` (`app/crm/base.py`, `app/crm/sqlite_mock_adapter.py`):** عقد مجرد `BaseCRMAdapter` (6 عمليات: `search_contact`, `get_lead_history`, `create_contact`, `update_contact`, `add_note`, `save_reply_draft`) يُنفَّذ حالياً عبر `SQLiteMockCRMAdapter` ويمكن استبداله مستقبلاً بـ `HubSpotCRMAdapter` أو `SalesforceCRMAdapter` دون تعديل الوكيل.
9. **`Permission Layer` (ضمن `app/agent/tool_gateway.py`):** سياسة `ask_on_write` (القراءة تلقائية، الكتابة تتطلب موافقة بشرية موقعة). *(ملاحظة اختلاف ملف عن الخطة: اقترحت الخطة ملفاً مستقلاً `app/governance/permissions.py`، بينما نُفّذت الطبقة بالكامل داخل `app/agent/tool_gateway.py`).*
10. **`PromptInjectionGuard` (`app/governance/prompt_guard.py`):** يحمي من حقن الأوامر المباشر (حظر عالي الخطورة قبل LLM بـ `SECURITY_BLOCKED`)، وغير المباشر داخل مخرجات الأدوات (توسيمها كبيانات غير موثوقة)، ومن تسريب الأسرار في مخرجات النموذج.
11. **`AuditLogRepository` و`JSONLTraceWriter` (`app/governance/audit_log.py`, `trace_writer.py`):**
    - `Audit Logs` (في SQLite): سجل حوكمة دائم للأحداث الأمنية وقرارات الموافقة والرفض (`approval_granted`/`approval_denied`) والتدقيق.
    - `JSONL Traces` (في `traces/*.jsonl`): سجل تسلسلي مفصل لكل تشغيل (`run_id`, `seq`) يشمل `llm_call` وتفاصيل `settlement` والتكلفة.
    - كلاهما يمر عبر `sanitize_payload()` التي تحجب جميع الأسرار وتسمح فقط بعدّادات الرموز الرقمية السبع (`ALLOWED_NUMERIC_TOKEN_KEYS`).
12. **`CostTracker` (`app/governance/cost_tracker.py`):** يطبّق `Reserve -> Execute -> Settle` بحساب `Decimal` دقيق تحت قفل ذري (`threading.Lock` + `BEGIN IMMEDIATE`)، يرفض الحجز إذا لم تكفِ الميزانية المتبقية تحت `$0.05`، ويستبعد تشغيلات Mock من `avg cost/task`.

---

## 8. دليل المستخدم العملي لاستخدام التطبيق خطوة بخطوة

1. **فتح التطبيق وبوابة الدخول:** افتح https://lead-qualification-crm-agent.onrender.com (أو محلياً عبر `python -m streamlit run streamlit_app.py`). إذا ظهرت شاشة **`الوصول مقيّد`**، أدخل `APP_ACCESS_CODE` واضغط **`فتح الوكيل`**.
2. **التبديل بين العربية والإنجليزية:** من أعلى الصفحة اختر **`العربية`** (RTL افتراضياً) أو **`English`** (LTR)؛ يتبدل التخطيط والنصوص فوراً دون فقدان الجلسة أو إعادة تشغيل الوكيل.
3. **الشريط الجانبي (`الحوكمة والتحكم في الوكيل`):** يعرض حالة الجلسة (`جلسة مصرح لها (X/25 طلب)`)، وزر **`قفل الجلسة / تسجيل الخروج`**، و**`وضع التشغيل`** (`محاكاة محلية` في التطوير المحلي، و`Gemini الحي` فقط في الإنتاج)، وإعدادات الحوكمة (`Customer service`, `ask_on_write`, `max_turns=8`, `$0.05 USD`).
4. **اختيار عينة أو كتابة استفسار:** اختر من **`عينات اختبار سريعة`** (6 عينات جاهزة) أو اكتب في **`استفسار العميل الوارد`**، واختر **`قناة التواصل`**، ثم اضغط **`تشغيل الوكيل المستقل`**.
5. **التعامل مع الموافقات البشرية (`موافقة بشرية مطلوبة`):** عند توقف الوكيل قبل أدوات الكتابة، راجع JSON المقترح لكل أداة، اختر **`موافقة (Approve)`** أو **`رفض (Deny)`** لكل أداة، ثم اضغط **`اعتماد القرارات البشرية واستئناف الوكيل`**.
6. **فهم التبويبات الخمسة للنتائج:**
   - **تبويب 1 (`التأهيل ومسودة الرد`):** الإجابة النهائية، درجة العميل (`/ 100`)، الأولوية، النية، تفاصيل BANT، ومسودة الرد المحفوظة (للقراءة فقط ولا تُرسل تلقائياً).
   - **تبويب 2 (`خطوات الوكيل وأدوات MCP`):** تسلسل الجولات (Turn 1..N)، الأدوات التي استُدعيت، مدخلاتها ومخرجاتها وحالتها.
   - **تبويب 3 (`ذاكرة SQLite وبيانات CRM`):** صندوق بحث مباشر بالبريد أو الاسم أو الشركة لاستعراض السجلات المحفوظة فعلياً في SQLite.
   - **تبويب 4 (`متتبع التكلفة والميزانية`):** 4 مؤشرات (التكلفة الفعلية، الرصيد المتبقي، إجمالي Tokens، متوسط التكلفة الحقيقية) + تفاصيل JSON.
   - **تبويب 5 (`سجلات التدقيق (Audit Logs)`):** جميع أحداث التدقيق الدائمة لهذا `run_id`.
7. **رسائل الخطأ:** تظهر بوضوح (مثل رفض رمز الدخول، تجاوز حد الطلبات `RateLimitExceededError`، فشل مزود Gemini دون تحويل صامت لـ Mock، أو توقف `budget_limit`).

---

## 9. مقارنة: وضع `Mock` مقابل `Gemini Live`

| المقارنة | `Mock` (`Local Mock`) | `Gemini Live` (`gemini-3.5-flash-lite`) |
| :--- | :--- | :--- |
| **مصدر الاستجابات** | محرك قواعد حتمي محلي (`MockProvider` في `app/providers/mock_provider.py`) | واجهة Google Gemini API الحية (`v1beta`) |
| **هل يستخدم Gemini فعلياً؟** | **لا** (ليس نموذج ذكاء اصطناعي حقيقياً) | **نعم** |
| **هل ينفذ Agent Loop؟** | **نعم** (دورة كاملة متعددة الجولات) | **نعم** |
| **هل يستدعي أدوات MCP؟** | **نعم** (عبر `ToolExecutionGateway` و`crm_mcp_server.py`) | **نعم** |
| **هل يمكن اختبار الموافقات؟** | **نعم** (`Pause/Resume` حقيقي) | **نعم** |
| **هل ينتج تكلفة Gemini حقيقية؟** | **لا** (`is_mock=True`، مستبعد من `avg cost/task`) | **نعم** (`is_mock=False`، يُحسَب من `usageMetadata`) |
| **الاستخدام المناسب** | التطوير المحلي، الاختبارات الآلية، والعرض البصري بدون إنفاق | بيئة الإنتاج (`Render`)، والتأهيل الحقيقي، وإنتاج `traces/*.jsonl` |

---

## 10. الأمان والحوكمة (وحدودها)

- **`APP_ACCESS_CODE` وتوقيع الجلسة (`app/governance/access_guard.py`):** يُتحقق من الرمز في الخلفية عبر `hmac.compare_digest`، وتُصدر جلسة خلفية موقعة (`auth_token`) بصلاحية `3600` ثانية (معرف الجلسة وحده لا يكفي). **الحدود:** هذا `Capstone Demo Guard` وليس نظام مصادقة إنتاجياً متكاملاً (`IAM/OAuth/RBAC`).
- **حدود الاستخدام (`Rate Limiting` و`Session Caps`):** `10` طلبات/دقيقة، `25` طلباً/جلسة، و`100,000` token/جلسة، وتُفحص داخل `AgentOrchestrator` نفسه لمنع التجاوز خارج Streamlit.
- **بوابة الأدوات ومنع التجاوز والـ Replay:** `GatewayCallProof` (لـ READ وWRITE) + `GatewayApprovalToken` (لـ WRITE) موقّعان بـ `HMAC-SHA256` مع استهلاك ذري لـ `nonce` و`jti` في `gateway_replay_tokens` يمنع إعادة الاستخدام حتى تحت التزامن (`ThreadPoolExecutor`) وبعد إعادة التشغيل.
- **الحماية من `Prompt Injection` وحجب الأسرار:** حظر عالي الخطورة قبل LLM (`SECURITY_BLOCKED`)، احتواء مخرجات الأدوات، وتنقيح الأسرار في `AuditLog`/`TraceWriter`/مخرجات النموذج (`AIza...`, `sk-...`, `auth_token`, `approval_token`).
- **ضبط الميزانية (`Budget Cap = $0.05`):** حجز مسبق وتحقق قبل الإرسال وتسوية فعلية تحت قفل ذري.

---

## 11. نتائج الاختبارات والأدلة الفعلية وملفات Traces الثلاثة

- **آخر نتيجة لمجموعة الاختبارات الكاملة (`python -m pytest -v -p no:cacheprovider tests/`):**
  - **`68 passed, 0 failed, 1 skipped`** (`32.57s`).
  - الاختبار المتجاوز الوحيد: `test_gemini_live_agent_loop_placeholder` (متجاوز عمداً في التشغيل المحلي لتجنب إنفاق API تلقائي).
- **ماذا أثبتت الاختبارات؟**
  - **MCP (`test_mcp_integration.py`):** اكتشاف الأدوات الـ 8، ورفض الاستدعاءات بدون `GatewayCallProof`/`GatewayApprovalToken` أو بتوقيع مزور أو `approval=true` أو `run_id` مختلف، ومنع Replay بعد إعادة تشغيل خادم MCP.
  - **SQLite Persistence (`test_memory_persistence.py`):** الفصل المنطقي للجداول، وقيد `CHECK (sent = 0)`، واستمرار الذاكرة وCRM و`nonce`/`jti` بعد إعادة التشغيل محلياً، وذرية التزامن.
  - **Prompt Injection (`test_prompt_injection.py`):** حظر الهجوم عالي الخطورة قبل LLM (`0` استدعاءات، `0` كتابات)، وتنقيح الأسرار، ومنع تزوير الموافقة، واحتواء الحقن غير المباشر.
  - **التكلفة (`test_cost_tracker.py`):** دقة `Decimal`، التزامن، `actual > reserved`، غياب `TokenUsage`، استبعاد Mock، وإيقاف `BUDGET_LIMIT`.
  - **الواجهة ثنائية اللغة (`test_ui_i18n.py` + `UI_BILINGUAL_VISUAL_REVIEW.md`):** العربية RTL الافتراضية، الإنجليزية LTR، وحفظ حالة `Execution Mode` و`Approve/Deny` و`pending_approval` عبر `ar -> en -> ar` دون إعادة تنفيذ (حكم المراجعة البصرية: **`PASS`**).
- **ما الذي لا تثبته الاختبارات المحلية؟** لا تثبت اتصال OpenAI الحي (`NOT VERIFIED`) ولا استمرارية SQLite على Render Free (`Ephemeral`).

### شرح السيناريوهات الثلاثة الحقيقية (`traces/*.jsonl` — جميعها `is_mock=false`)
1. **`traces/success_1.jsonl` (نجاح كامل):** استفسار `Sarah Jenkins` -> `5` استدعاءات Gemini، `13,914` tokens، `$0.00650840` -> قراءة وبانت (`95/100 High`) -> موافقة بشرية على `create_crm_contact` و`save_reply_draft` -> كتابة ناجحة في SQLite و`final_answer`.
2. **`traces/near_failure_recovery.jsonl` (تعافٍ من رفض/قرب فشل):** متابعة `Sarah Jenkins` مع مرجع قديم `CRM-999999` -> استعادة `crm_cnt_b3811624` بالبريد الإلكتروني -> اقتراح 3 عمليات كتابة -> رفضها جميعاً (`Read-only qualification requested`) -> تعافي الوكيل وإصدار التقرير النهائي بنجاح (`4` استدعاءات، `9,313` tokens، `$0.00439110`).
3. **`traces/explicit_failure.jsonl` (فشل/توقف صريح آمن):** استفسار `David Miller – Miller Dental Clinics` -> `2` استدعاءات Gemini (`2,973` tokens، `$0.00156730`) -> طلب موافقة على الكتابة -> رفض بشري صريح (`approval_denied`) بصفر كتابات في SQLite -> إيقاف الاستدعاء الثالث بسبب `budget_limit` (`status="stopped"`) مع تطابق كامل `11` Trace / `11` Audit.
- **ملاحظة تاريخية شفافة:** أُنتج `success_1.jsonl` و`near_failure_recovery.jsonl` قبل إصلاح تسجيل `run_finished(completed)` في `resume_after_approval()` ولم يُعَد توليدهـما؛ بينما أُنتج `explicit_failure.jsonl` وتشغيل Render الحي `run_bfc74caf3b` بعد الإصلاح وأثبتا التطابق الكامل مع `Audit Logs`.

---

## 12. التكلفة والاستهلاك (وفق `cost_analysis.md`)

- **الأسعار الرسمية (`gemini-3.5-flash-lite`، موثقة في `2026-12-03` من Google AI Pricing):** `$0.30` لكل 1M Input Tokens، و`$2.50` لكل 1M Output Tokens.
- **التكلفة الفعلية المسجّلة (`0` Mock):**
  - **متوسط التكلفة للـ 3 مهام الرسمية (`traces/*.jsonl`):** `$0.01246680 / 3` = **`$0.00415560` / مهمة** (`11` استدعاءً، `26,200` tokens).
  - **اختبار Render الحي (`run_bfc74caf3b`):** `$0.00667290` (`5` استدعاءات، `14,037` tokens — الحد التحفظي الأعلى).
  - **محاولتان تطويريتان سابقتان متوقفتان:** `$0.00265020` (`4` استدعاءات، `5,446` tokens).
  - **الإجمالي التراكمي الكلي لجميع التشغيلات الستة:** **`$0.02178990`** (`20` استدعاءً، `45,683` tokens).
- **التوقع الشهري (التمرين `12.1` — افتراض صريح: `1 مهمة لكل مستخدم شهرياً`):**
  - **100 مستخدم/شهر (`100` مهمة):** **`$0.42`** (حد تحفظي `$0.67`).
  - **1,000 مستخدم/شهر (`1,000` مهمة):** **`$4.16`** (حد تحفظي `$6.67`).
  - **10,000 مستخدم/شهر (`10,000` مهمة):** **`$41.56`** (حد تحفظي `$66.73`).
- **عوامل تغيّر التكلفة:** طول رسائل العملاء، عدد الجولات قبل الإنهاء، نسبة المهام المحجوبة أمنياً قبل LLM (`$0.00`)، وتغيّر تسعير Gemini مستقبلاً.

---

## 13. النشر والقيود وما لا يفعله المشروع

### 13.1 النشر على Render Free (`render.yaml`)
- يعمل بأمر `streamlit run streamlit_app.py --server.port $PORT --server.address 0.0.0.0`، والمتغيران السريان `GEMINI_API_KEYS` و`APP_ACCESS_CODE` مضبوطان في لوحة Render السرية فقط (`sync: false`).
- **القيود الموثّقة:**
  1. `Render Free` يستخدم نظام ملفات مؤقتاً (`Ephemeral`)، فتُعاد تهيئة `SQLite` وتُصفَّر عدادات `Rate Limiting` وجلسات التفويض عند إعادة التشغيل (استمرارية SQLite مثبتة محلياً فقط).
  2. `OpenAI Live` معطّل في الإنتاج وموثّق كـ `NOT VERIFIED`؛ ولا يوجد تحويل صامت إلى Mock عند فشل Gemini.
  3. عنوان تبويب المتصفح `<title>` يبقى بالعربية بعد التبديل للإنجليزية (قيد `st.set_page_config` في Streamlit).

### 13.2 ما الذي لا يفعله المشروع؟
- **ليس** نظام CRM إنتاجياً متكاملاً بل محاكي CRM (`SQLiteMockCRMAdapter`) قابل للاستبدال.
- **لا يتصل حالياً** بـ HubSpot أو Salesforce الحقيقيين (عقد `BaseCRMAdapter` جاهز للتطوير المستقبلي فقط).
- **لا يرسل** أي بريد إلكتروني أو رسالة فعلية (يحفظ مسودات فقط بقيد `CHECK (sent = 0)`).
- **لا ينفذ** عمليات بيع أو تحصيل أموال، ولا يقرر وحده تنفيذ الكتابة، ولا يعمل كـ `Multi-Agent`.
- **قبل الاستخدام التجاري في شركة حقيقية يحتاج:** مصادقة مؤسسية (`OAuth/RBAC`)، قاعدة بيانات دائمة (`PostgreSQL`)، موصّل CRM فعلي (`HubSpot/Salesforce API`)، وتكامل بريد إلكتروني مُراقَب.

---


## 14. قاموس المصطلحات

| المصطلح | المعنى بالعربية | شرح مبسط | دوره في هذا المشروع |
| :--- | :--- | :--- | :--- |
| **Lead** | عميل محتمل | شخص/شركة استفسر عن خدمة ولم يشترِ بعد | الاستفسار الوارد الذي يحلله الوكيل |
| **Lead Qualification** | تأهيل العملاء | تقييم جدّية العميل وأولويته | حساب درجة BANT (`0–100`) وتصنيف النية والأولوية |
| **CRM** | إدارة علاقات العملاء | قاعدة بيانات جهات الاتصال والصفقات والمتابعة | يُحاكى عبر `SQLiteMockCRMAdapter` في 4 جداول |
| **BANT** | الميزانية/الصلاحية/الحاجة/الوقت | إطار قياسي لتقييم فرص البيع | يُنفَّذ برمجياً عبر أداة `score_lead_bant` |
| **AI Agent** | وكيل ذكاء اصطناعي | نظام يقرر الخطوات ويستدعي الأدوات لتحقيق هدف | `AgentOrchestrator` بدورة مستقلة محكومة |
| **Agent Loop** | حلقة الوكيل | تكرار (تفكير -> أداة -> نتيجة) حتى الإنهاء | حلقة `for turn in range(1, max_turns+1)` |
| **LLM** | نموذج لغوي كبير | نموذج يفهم النص ويقرر استدعاء الأدوات | `gemini-3.5-flash-lite` |
| **Tool Calling** | استدعاء الأدوات | طلب النموذج تنفيذ دالة محددة بمعاملات مهيكلة | `functionCall` مع `thoughtSignature` في `GeminiProvider` |
| **MCP** | بروتوكول سياق النموذج | بروتوكول معياري لربط الوكيل بخوادم الأدوات | يربط `ProjectMCPClient` بـ `crm_mcp_server.py` |
| **MCP Server / Client** | خادم / عميل MCP | الخادم يعرّض الأدوات والعميل يستدعيها | `mcp_server/crm_mcp_server.py` و`app/mcp_client.py` |
| **SQLite** | قاعدة بيانات ملفية | قاعدة علائقية خفيفة مدمجة في Python | تخزن الذاكرة وCRM وAudit والـ Replay والميزانية |
| **CRMAdapter** | محوّل CRM | واجهة برمجية تفصل الوكيل عن نوع نظام CRM | `BaseCRMAdapter` -> `SQLiteMockCRMAdapter` |
| **Permission Layer** | طبقة الصلاحيات | تتحكم فيما يُسمح للوكيل بفعله تلقائياً أو بموافقة | سياسة `ask_on_write` في `ToolExecutionGateway` |
| **Human-in-the-Loop** | إشراك الإنسان | إيقاف الوكيل لأخذ قرار بشري قبل إجراء حساس | شاشة `Approve / Deny` و`PausedRunState` |
| **Prompt Injection** | حقن الأوامر | نص خبيث يحاول خداع النموذج لتجاوز قواعده | يُفحص ويُحظر عبر `PromptInjectionGuard` |
| **Audit Log** | سجل التدقيق | سجل دائم للقرارات والأحداث الأمنية | جدول `audit_logs` في SQLite |
| **Trace (JSONL)** | سجل التتبع | ملف سطور JSON يوثق تسلسل تنفيذ كل مهمة | `traces/success_1.jsonl`, `near_failure_recovery.jsonl`, `explicit_failure.jsonl` |
| **Token (Input / Output)** | وحدة نصية (إدخال / إخراج) | أصغر وحدة يحاسب عليها النموذج | تُقاس من `usageMetadata` لحساب التكلفة بدقة |
| **Budget Cap** | سقف الميزانية | الحد الأقصى للإنفاق المسموح لكل مهمة | `$0.05 USD` مفروض ذرياً عبر `CostTracker` |
| **Mock / Gemini Live** | محاكاة محلية / تشغيل حي | محاكاة قواعدية للاختبار مقابل اتصال فعلي بـ Gemini | مفصولان بوسم `is_mock`؛ وMock معطّل في الإنتاج |
| **Streamlit** | إطار واجهات Python | لبناء تطبيقات ويب تفاعلية بسرعة | الواجهة الوحيدة للمشروع (`streamlit_app.py`) |
| **RTL / LTR** | يمين-ليسار / يسار-ليمين | اتجاه تخطيط الصفحة للعربية والإنجليزية | يُبدَّل فورياً عبر `app/ui/i18n.py` مع عزل LTR للعناصر التقنية |
