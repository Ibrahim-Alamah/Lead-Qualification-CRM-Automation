# Cost Analysis — Lead Qualification & CRM Automation Autonomous AI Agent

**Approved Production Provider & Model:** Google Gemini — `gemini-3.5-flash-lite`  
**Official Pricing Source:** [Google AI for Developers — Gemini API Pricing](https://ai.google.dev/gemini-api/docs/pricing)  
**Pricing Verification Date:** `2026-12-03`  
**Task Budget Cap (`AGENT_BUDGET_CAP_USD`):** `$0.05` USD per task (enforced atomically via `CostTracker` `Reserve -> Execute -> Settle`)  
**Mock Exclusion Policy:** `MockProvider` (`is_mock=True`) runs are **strictly excluded** from all real token usage, real spend, `avg cost/task`, and monthly projections. OpenAI live execution is `NOT VERIFIED` and disabled in production (`ENABLE_OPENAI_FALLBACK=False`).

---

## 1. Official Verified Pricing & Calculation Formula

| Provider | Approved Model | Input Price (per 1M tokens) | Output Price (per 1M tokens) | Verified At |
| :--- | :--- | :---: | :---: | :---: |
| Google Gemini | `gemini-3.5-flash-lite` | **`$0.30`** | **`$2.50`** | `2026-12-03` |

Exact `Decimal` formula implemented in `app/governance/cost_tracker.py` (`CostTracker.calculate_cost_usd`):

$$\text{Cost}_{\text{USD}} = \left(\frac{\text{prompt\_tokens}}{1{,}000{,}000} \times \$0.30\right) + \left(\frac{\text{completion\_tokens}}{1{,}000{,}000} \times \$2.50\right)$$

All token counts are extracted directly from Gemini's actual `usageMetadata` (`promptTokenCount`, `candidatesTokenCount`, `totalTokenCount`) with zero fabricated counts.

---

## 2. Actual Live Gemini Execution Breakdown (All Real Runs — Zero Double-Counting)

### A. Official Deliverable Runs (3 Trace Files — Primary Basis for `avg cost/task`)

| Run ID / Trace File | Scenario | Live Calls | Mock Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `success_1` ([traces/success_1.jsonl](traces/success_1.jsonl)) | Enterprise Lead (`Sarah Jenkins`) — Read + BANT + Human Approval + CRM Writes | `5` | `0` | `12,853` | `1,061` | `13,914` | **`$0.00650840`** |
| `near_failure_recovery` ([traces/near_failure_recovery.jsonl](traces/near_failure_recovery.jsonl)) | Expansion Follow-up — Read + History Recovery + Denied Writes + Clean Completion | `4` | `0` | `8,587` | `726` | `9,313` | **`$0.00439110`** |
| `explicit_failure` ([traces/explicit_failure.jsonl](traces/explicit_failure.jsonl)) | SMB Lead (`David Miller`) — Read + Explicit Human Denial (`approval_denied`) + `budget_limit` Stop | `2` | `0` | `2,666` | `307` | `2,973` | **`$0.00156730`** |
| **Subtotal (3 Official Trace Deliverables)** | **3 Live Gemini Tasks (`is_mock=False`)** | **`11`** | **`0`** | **`24,106`** | **`2,094`** | **`26,200`** | **`$0.01246680`** |

### B. Live Production Verification Run on Render Free

| Run ID | Environment & Scenario | Live Calls | Mock Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `run_bfc74caf3b` | Render Free Live Demo (`https://lead-qualification-crm-agent.onrender.com`) — Enterprise Sales (`Sarah Jenkins`), Human Approval (`create_crm_contact`, `save_reply_draft`), `add_crm_note` blocked without approval | `5` | `0` | `12,918` | `1,119` | `14,037` | **`$0.00667290`** |

### C. Earlier Development / Aborted Live Attempts (Included in Grand Total Spend)

To avoid omitting any real API spend, the two pre-fix live attempts that consumed real Gemini tokens during Phase 4 verification are transparently accounted for:

| Attempt | Cause / Resolution | Live Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Aborted Attempt 1 (`success_1` Turn 1) | Stopped at Turn 2 with HTTP 400 (`thoughtSignature` missing) — fixed in `app/providers/gemini_provider.py` | `1` | `1,194` | `204` | `1,398` | `$0.00086820` |
| Aborted Attempt 2 (pre-hard-block `explicit_failure`) | `PromptInjectionGuard` flagged input before pre-LLM hard-block (`SECURITY_BLOCKED`) was added — fixed in `app/agent/orchestrator.py` | `3` | `3,790` | `258` | `4,048` | `$0.00178200` |
| **Subtotal (2 Aborted Dev Attempts)** | — | **`4`** | **`4,984`** | **`462`** | **`5,446`** | **`$0.00265020`** |

### D. Grand Total Cumulative Real Gemini Spend (All 6 Live Runs — Zero Mock Contamination)

| Category | Runs | Live Gemini Calls | Mock Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 3 Official Trace Deliverables (Section 2.A) | `3` | `11` | `0` | `24,106` | `2,094` | `26,200` | `$0.01246680` |
| 1 Render Free Live Deployment Test (`run_bfc74caf3b`, Section 2.B) | `1` | `5` | `0` | `12,918` | `1,119` | `14,037` | `$0.00667290` |
| 2 Earlier Aborted Dev Attempts (Section 2.C) | `2` | `4` | `0` | `4,984` | `462` | `5,446` | `$0.00265020` |
| **Grand Total (All Real Gemini Executions)** | **`6`** | **`20`** | **`0`** | **`42,008`** | **`3,675`** | **`45,683`** | **`$0.02178990`** |

---

## 3. Distinction Between Cost Metrics (`avg cost/task` vs. Render Run vs. Cumulative Spend)

1. **Primary `avg cost/task` (3 Official Trace Deliverables — Basis for Baseline Projections):**
   $$\text{avg cost/task}_{\text{3 traces}} = \frac{\$0.01246680}{3} = \mathbf{\$0.00415560\text{ USD / task}}$$
   - Average tokens per task: `8,733` tokens (`8,035` prompt + `698` completion); average calls: `3.67` calls.
   - Represents a balanced mix of full enterprise write-approved runs (`success_1`), read/recovery runs (`near_failure_recovery`), and human-denied/short-stopped runs (`explicit_failure`).
   - Headroom under `$0.05` task budget cap: **~12.0x** (`8.3%` of cap used on average).

2. **Additional Live Render Deployment Verification Run (`run_bfc74caf3b`):**
   - Cost: **`$0.00667290` USD** (`5` calls, `14,037` tokens — `13.3%` of the `$0.05` cap).
   - Serves as the **conservative upper-bound benchmark** for a full multi-turn Enterprise inquiry in live Render production (including 2 extra turns where unapproved `add_crm_note` calls were blocked by `ask_on_write`).
   - *(Reference only: if `run_bfc74caf3b` is averaged together with the 3 official trace deliverables across 4 completed tasks, the 4-task average is `$0.01913970 / 4 = $0.00478493` USD / task.)*

3. **Grand Total Cumulative Spend (All 6 Live Runs Including 2 Aborted Dev Attempts):**
   - Total real API spend across the entire project lifecycle: **`$0.02178990` USD** (`20` live calls, `45,683` tokens, `0` Mock calls).

---

## 4. Monthly Cost Projection (`monthly projection` — Exercise 12.1, p. 258)

### Explicit Modeling Assumptions
1. **Model & Pricing:** `gemini-3.5-flash-lite` at `$0.30/1M` input tokens and `$2.50/1M` output tokens (verified `2026-12-03`).
2. **Users-to-Tasks Assumption (Explicit):** **`1 task per user per month`** (so `100 users/month = 100 tasks/month`, `1,000 users/month = 1,000 tasks/month`, and `10,000 users/month = 10,000 tasks/month`; users and tasks are tracked explicitly rather than conflated—if a deployment averages $k$ tasks per user per month, multiply the figures below by $k$).
3. **Baseline Unit Cost (`$0.00415560` / task):** Average across the 3 official balanced Capstone trace deliverables.
4. **Conservative Upper-Bound Unit Cost (`$0.00667290` / task):** Based on the live Render Free full-enterprise run (`run_bfc74caf3b`), assuming 100% of users submit multi-turn Enterprise inquiries with approved CRM writes.
5. **Hard Budget Cap (`$0.05` / task):** Atomic per-task ceiling enforced by `CostTracker`; high-risk direct prompt injections are blocked prior to LLM execution (`$0.00` API cost).

| Monthly Active Users | Assumed Monthly Tasks (`1 task/user/month`) | Baseline Projection (`$0.00415560` / task) | Conservative Upper Bound (`$0.00667290` / task) | Worst-Case Hard Cap (`$0.05` / task) |
| :---: | :---: | :---: | :---: | :---: |
| **100 users / month** *(Ex. 12.1)* | `100 tasks` | **`$0.42`** (`$0.4156`) | `$0.67` (`$0.6673`) | `$5.00` |
| **1,000 users / month** *(Ex. 12.1)* | `1,000 tasks` | **`$4.16`** (`$4.1556`) | `$6.67` (`$6.6729`) | `$50.00` |
| **10,000 users / month** *(Extra Tier)* | `10,000 tasks` | **`$41.56`** (`$41.5560`) | `$66.73` (`$66.7290`) | `$500.00` |

---

## 5. Cost Governance Guarantees

1. **Atomic Pre-Call Reserve & Post-Call Settle:** `CostTracker` reserves a conservative upper-bound estimate before every LLM dispatch and settles against actual `usageMetadata` after response receipt under a concurrency lock (`BEGIN IMMEDIATE` + thread lock).
2. **Dynamic `max_output_tokens` Clamping:** Remaining task budget dynamically clamps `max_output_tokens` prior to dispatch.
3. **Zero Silent Fallback & Zero Fabricated Costs:** Missing `usageMetadata` or unverified model pricing fails closed (`PricingUnavailableError` / `cost_fully_known=False`) and never fabricates `$0.00`.
