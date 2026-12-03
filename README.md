# Lead Qualification & CRM Automation Autonomous AI Agent

**Capstone Domain (Chapter 12.10):** `Customer service`  
**Architecture:** Single Autonomous AI Agent (`Agent Loop` + `Tool Calling` + Real `MCP Server/Client` + `SQLite` + `Streamlit` UI)  
**Approved Production LLM:** Google Gemini — `gemini-3.5-flash-lite`  
**Real Average Cost per Task (`avg cost/task`):** **`$0.00415560` USD** (based on 3 real Gemini runs; see [cost_analysis.md](cost_analysis.md))

---

## 1. Problem, Solution & Scope

Sales and customer-service teams receive high volumes of unstructured inbound inquiries across web forms, email, and chat. Manually triaging leads, checking CRM history, scoring BANT fit, logging notes, and drafting replies is slow and inconsistent—while giving an unconstrained LLM direct write access to a CRM creates serious security, prompt-injection, and cost risks.

This project implements a **governed Single Autonomous AI Agent** (`Customer service` domain) that:
1. Understands inbound customer inquiries and extracts structured contact/project details.
2. Searches persistent `Agent Memory` and `CRM Data` via a **real Model Context Protocol (MCP)** server (`stdio`).
3. Evaluates lead quality using the **BANT** framework (`Budget`, `Authority`, `Need`, `Timeline`) and assigns an intent category, score (`0–100`), and priority (`High` / `Medium` / `Low`).
4. Enforces **`ask_on_write`** human-in-the-loop approval before any CRM mutation (`create_crm_contact`, `update_crm_contact`, `add_crm_note`, `save_reply_draft`)—**never sending real emails or external messages**.
5. Tracks actual token usage and enforces an atomic **`$0.05` USD per-task budget cap** (`Reserve -> Execute -> Settle`).

**Sole Capstone UI:** `streamlit_app.py` (`Streamlit` is the sole interface for Capstone execution and deployment; legacy `FastAPI` and static HTML/JS files are excluded from Capstone runtime and deployment).

---

## 2. Architecture

```mermaid
flowchart TD
    UI["Streamlit UI — Sole Interface (streamlit_app.py)"] --> ACCESS["CapstoneAccessGuard (APP_ACCESS_CODE + Session Auth + Rate Limiting)"]
    ACCESS --> ORCH["AgentOrchestrator (Single Agent Loop | max_turns=8)"]
    ORCH --> GUARD["PromptInjectionGuard (Pre-LLM High-Risk Block + Indirect Tool Output Scan + Output Redaction)"]
    ORCH --> LLM["LLMRouter (Gemini Primary: gemini-3.5-flash-lite | OpenAI Design Fallback Disabled | No Auto-Mock)"]
    ORCH --> COST["CostTracker (Atomic Reserve -> Execute -> Settle | $0.05 Cap)"]
    ORCH --> TRACE["JSONLTraceWriter (traces/*.jsonl)"]
    ORCH --> GATE["ToolExecutionGateway (SOLE Mandatory Path | ask_on_write | GatewayCallProof + GatewayApprovalToken)"]
    GATE --> AUDIT["AuditLogRepository (SQLite: Audit Logs)"]
    GATE --> MCPC["ProjectMCPClient (app/mcp_client.py)"]
    MCPC <-->|MCP stdio| MCPS["Project MCP Server (mcp_server/crm_mcp_server.py)"]
    MCPS --> MEM["SQLiteMemoryStore (SQLite: Agent Memory)"]
    MCPS --> CRM["SQLiteMockCRMAdapter (SQLite: CRM Data)"]
```

### Approved Tools (8 Tools — Exposed via Real MCP Server)

| # | Tool Name | Access | Policy (`ask_on_write`) | Description |
| :-: | :--- | :---: | :---: | :--- |
| 1 | `search_memory_leads` | `READ` | Automatic | Search persistent SQLite `Agent Memory` for prior inquiries and customer context. |
| 2 | `search_crm_contact` | `READ` | Automatic | Search SQLite `CRM Data` by email or company. |
| 3 | `get_crm_lead_history` | `READ` | Automatic | Retrieve contact profile, deals, notes, and saved drafts. |
| 4 | `score_lead_bant` | `READ` | Automatic | Compute structured BANT breakdown, intent category, lead score (`0–100`), and priority. |
| 5 | `create_crm_contact` | `WRITE` | **Human Approval Required** | Create a new CRM contact and optional deal via `CRMAdapter`. |
| 6 | `update_crm_contact` | `WRITE` | **Human Approval Required** | Update an existing CRM contact record. |
| 7 | `add_crm_note` | `WRITE` | **Human Approval Required** | Append qualification notes to an existing CRM contact. |
| 8 | `save_reply_draft` | `WRITE` | **Human Approval Required** | Save a personalized reply draft (`sent = 0` enforced by DB constraint; never sends real emails). |

---

## 3. Core Components

- **Agent Loop & Specification:** `app/agent/orchestrator.py` (stateful mid-run Pause/Resume without repeating prior READ/LLM steps) and [agent_spec.md](agent_spec.md).
- **MCP Server & Client:** `mcp_server/crm_mcp_server.py` (`mcp` `MCPServer` over `stdio`) and `app/mcp_client.py` (`ProjectMCPClient`). Every tool call is verified at the MCP Server boundary via `BoundaryVerifier`.
- **SQLite Logical Separation:** `app/storage/database.py` initializes SQLite automatically on startup with three logically separated domains:
  - **Agent Memory:** `memory_inquiries`, `memory_customer_context` (`app/storage/memory_store.py`).
  - **CRM Data:** `crm_contacts`, `crm_deals`, `crm_notes`, `crm_reply_drafts` (`app/crm/base.py` -> `app/crm/sqlite_mock_adapter.py`).
  - **Audit Logs & Governance:** `audit_logs` (`app/governance/audit_log.py`), `gateway_replay_tokens`, and `CostTracker` ledger (`app/governance/cost_tracker.py`).
- **Permission Layer & Gateway Enforcement:** `app/agent/tool_gateway.py` enforces `ToolExecutionGateway` as the sole execution path for all `READ` and `WRITE` tools using HMAC-SHA256 `GatewayCallProof` (9 bound fields + atomic single-use `nonce`) and single-use human `GatewayApprovalToken` (`jti` replay protection) for `WRITE` tools. Any LLM-supplied approval flag (`approval=true`) is stripped and rejected.
- **Prompt Injection Defense:** `app/governance/prompt_guard.py` blocks high-risk direct prompt injections **prior to any LLM call** (`termination_reason="security_blocked"`), quarantines untrusted tool outputs against indirect injection, and redacts accidental secret patterns from outputs.
- **Audit Logs & JSONL Traces:** `app/governance/audit_log.py` and `app/governance/trace_writer.py` record sanitized, secret-free events with numeric LLM token counts preserved and full Pause/Resume alignment.
- **Cost Tracker & Budget Enforcement:** `app/governance/cost_tracker.py` enforces `budget_cap = $0.05 USD` via atomic `Reserve -> Execute -> Settle` using `Decimal` math, dynamic `max_output_tokens` clamping, verified pricing (`2026-12-03`), and strict exclusion of `Mock` runs from real cost averages.

---

## 4. Local Setup & Running

### Prerequisites
- Python `3.11+`
- A Google Gemini API key (`GEMINI_API_KEYS`)

### Installation
```bash
pip install -r requirements.txt
```

### Environment Configuration
Copy `.env.example` to `.env` and configure values locally (**never commit `.env`**):
```bash
cp .env.example .env
```

Key environment variables (set in `.env` locally or in Render Secret Environment Variables in production):
- `APP_ENV`: `development` (local) or `production` (Render)
- `LLM_PROVIDER`: `gemini`
- `GEMINI_MODEL`: `gemini-3.5-flash-lite`
- `GEMINI_MODEL_APPROVED`: `True` (only after explicit model verification & approval)
- `GEMINI_API_KEYS`: Your Gemini API key(s), comma-separated (**secret — never committed**)
- `APP_ACCESS_CODE`: Access code required to unlock the Streamlit demo (**secret — never committed**)
- `ALLOW_MOCK_FALLBACK`: `False`
- `ENABLE_OPENAI_FALLBACK`: `False`
- `AGENT_MAX_TURNS`: `8`
- `AGENT_BUDGET_CAP_USD`: `0.05`
- `AGENT_PERMISSION_POLICY`: `ask_on_write`
- `SQLITE_DB_PATH`: `data/agent_state.db`
- `TRACES_DIR`: `traces`

### Run the Streamlit Application (Sole UI)
```bash
streamlit run streamlit_app.py
```

### Run Local Test Suite (Phases 1–4)
```bash
python -m pytest -v -p no:cacheprovider tests/test_agent_loop.py tests/test_memory_persistence.py tests/test_mcp_integration.py tests/test_prompt_injection.py tests/test_permissions_and_audit.py tests/test_cost_tracker.py tests/test_e2e_capstone.py tests/test_key_manager.py tests/test_schemas.py
```
Latest local suite result: **`63 passed, 0 failed, 1 skipped`** (`test_gemini_live_agent_loop_placeholder` skipped to avoid unapproved live API spend).

---

## 5. Cost Summary & Official Traces

- **Approved Model:** `gemini-3.5-flash-lite` (`$0.30 / 1M` input tokens, `$2.50 / 1M` output tokens; verified `2026-12-03` from [Google AI Pricing](https://ai.google.dev/gemini-api/docs/pricing)).
- **Real Average Cost per Task (`avg cost/task`):** **`$0.00415560` USD** across the 3 official live Gemini traces (`Mock` excluded).
- **Monthly Projection (Baseline):** `$0.42` (100 tasks), `$4.16` (1,000 tasks), `$41.56` (10,000 tasks). See [cost_analysis.md](cost_analysis.md) for full details including all historical live spend (`$0.01511700` total across 5 live runs).
- **Official Real Gemini Traces (`is_mock=false`):**
  - [traces/success_1.jsonl](traces/success_1.jsonl) (`5` Gemini calls, `13,914` tokens, `$0.00650840`)
  - [traces/near_failure_recovery.jsonl](traces/near_failure_recovery.jsonl) (`4` Gemini calls, `9,313` tokens, `$0.00439110`)
  - [traces/explicit_failure.jsonl](traces/explicit_failure.jsonl) (`2` Gemini calls, `2,973` tokens, `$0.00156730`, human denial + `budget_limit`)

---

## 6. Deployment & Known Limitations (Mandatory Disclosures)

Deployment is configured via [render.yaml](render.yaml) for **Render Free** using:
```bash
streamlit run streamlit_app.py --server.port $PORT --server.address 0.0.0.0
```

**Explicit Operational & Security Disclosures:**
1. **Render Free Ephemeral Filesystem:** Render Free uses an **ephemeral filesystem**. Local SQLite data (`data/agent_state.db`) may be lost whenever the container restarts or redeploys. SQLite is automatically initialized on every startup.
2. **Reset of Rate Limits & Session Authorizations on Restart:** Rate-limiting counters (`10 req/min`), per-session request/token limits (`25 req/session`, `100,000 tokens/session`), and backend session authorization state stored in memory/ephemeral storage **reset completely on Render Free restarts or redeploys**, requiring users to re-authenticate with `APP_ACCESS_CODE`.
3. **Local-Only SQLite Restart Verification:** SQLite persistence across restarts was verified **locally only** (`tests/test_memory_persistence.py` and `tests/test_mcp_integration.py`). No claim of persistence across restarts is made for Render Free.
4. **OpenAI Live Status (`NOT VERIFIED`):** OpenAI remains a design-only fallback (`ENABLE_OPENAI_FALLBACK=False` in production), tested locally via `HTTP Mock` only. Live OpenAI connectivity is explicitly **`NOT VERIFIED`**.
5. **Gemini Sole Active Primary & No Silent Mock Fallback:** Google Gemini (`gemini-3.5-flash-lite`) is the sole active production provider. If Gemini fails, the application surfaces an explicit, controlled error (`ProviderError`) and **never silently falls back to `MockProvider`**.
6. **Capstone Demo Access Guard Scope:** `APP_ACCESS_CODE`, backend session tokens, and `Rate Limiting` (`app/governance/access_guard.py`) are designed specifically to protect this public **Capstone demo** on Render Free and are **not a replacement** for a full production enterprise authentication/authorization system (IAM / OAuth / RBAC).

---

## 7. Submission Links (LMS Deliverables)

- **Public GitHub Repository:** [https://github.com/Ibrahim-Alamah/Lead-Qualification-CRM-Automation](https://github.com/Ibrahim-Alamah/Lead-Qualification-CRM-Automation)
- **Render Free Live Demo URL:** [https://lead-qualification-crm-agent.onrender.com](https://lead-qualification-crm-agent.onrender.com) *(protected by `APP_ACCESS_CODE`; see Render Free ephemeral disclosures in Section 6)*
- **Agent Specification:** [agent_spec.md](agent_spec.md)
- **Cost Analysis:** [cost_analysis.md](cost_analysis.md)
- **Traces:** [traces/success_1.jsonl](traces/success_1.jsonl), [traces/near_failure_recovery.jsonl](traces/near_failure_recovery.jsonl), [traces/explicit_failure.jsonl](traces/explicit_failure.jsonl)
