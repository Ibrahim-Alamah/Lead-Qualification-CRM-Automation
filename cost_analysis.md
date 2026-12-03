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

## 2. Actual Live Gemini Execution Breakdown (All Real Runs)

### A. Final Capstone Deliverable Runs (3 Official Traces — Basis for `avg cost/task`)

| Run ID / Trace File | Scenario | Live Calls | Mock Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `success_1` ([traces/success_1.jsonl](traces/success_1.jsonl)) | Enterprise Lead (`Sarah Jenkins`) — Read + BANT + Human Approval + CRM Writes | `5` | `0` | `12,853` | `1,061` | `13,914` | **`$0.00650840`** |
| `near_failure_recovery` ([traces/near_failure_recovery.jsonl](traces/near_failure_recovery.jsonl)) | Expansion Follow-up — Read + History Recovery + Denied Writes + Clean Completion | `4` | `0` | `8,587` | `726` | `9,313` | **`$0.00439110`** |
| `explicit_failure` ([traces/explicit_failure.jsonl](traces/explicit_failure.jsonl)) | SMB Lead (`David Miller`) — Read + Explicit Human Denial (`approval_denied`) + `budget_limit` Stop | `2` | `0` | `2,666` | `307` | `2,973` | **`$0.00156730`** |
| **Subtotal (3 Official Capstone Tasks)** | **3 Live Gemini Tasks (`is_mock=False`)** | **`11`** | **`0`** | **`24,106`** | **`2,094`** | **`26,200`** | **`$0.01246680`** |

### B. Earlier Development / Aborted Live Attempts (Included in Grand Total Spend)

To avoid omitting any real API spend, the following two pre-fix live attempts that consumed real Gemini tokens during Phase 4 verification are transparently accounted for:

| Attempt | Cause / Resolution | Live Calls | Prompt Tokens | Completion Tokens | Total Tokens | Actual Cost (USD) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Aborted Attempt 1 (`success_1` Turn 1) | Stopped at Turn 2 with HTTP 400 (`thoughtSignature` missing) — fixed in `app/providers/gemini_provider.py` | `1` | `1,194` | `204` | `1,398` | `$0.00086820` |
| Aborted Attempt 2 (pre-hard-block `explicit_failure`) | `PromptInjectionGuard` flagged input before pre-LLM hard-block (`SECURITY_BLOCKED`) was added — fixed in `app/agent/orchestrator.py` | `3` | `3,790` | `258` | `4,048` | `$0.00178200` |
| **Subtotal (2 Aborted Dev Attempts)** | — | **`4`** | **`4,984`** | **`462`** | **`5,446`** | **`$0.00265020`** |

### C. Grand Total Real Gemini Spend (Zero Mock Contamination)

- **Total Live Gemini Calls (all 5 live executions):** `15` calls (`0` Mock calls)
- **Total Real Tokens Consumed:** `29,090` prompt + `2,556` completion = **`31,646` tokens**
- **Grand Total Real Gemini Spend:** `$0.01246680 + $0.00265020` = **`$0.01511700` USD**

---

## 3. Real Average Cost per Task (`avg cost/task`)

- **Primary Metric (3 Official Final Capstone Tasks):**
  $$\text{avg cost/task} = \frac{\$0.01246680}{3} = \mathbf{\$0.00415560\text{ USD / task}}$$
  - Average tokens per task: `8,733` tokens (`8,035` prompt + `698` completion)
  - Average LLM calls per task: `3.67` calls
  - Headroom under `$0.05` task budget cap: **~12.0x** (`8.3%` of cap used on average)

- **Conservative Upper-Bound Benchmark (Full Enterprise Success Run — `success_1`):**
  - Cost: **`$0.00650840` USD / task** (`5` calls, `13,914` tokens — `13.0%` of the `$0.05` cap)

---

## 4. Monthly Cost Projection (`monthly projection`)

### Projection Assumptions
1. **Model & Pricing:** `gemini-3.5-flash-lite` at `$0.30/1M` input and `$2.50/1M` output (verified `2026-12-03`).
2. **Baseline Mix (`avg cost/task = $0.00415560`):** Reflects a balanced real-world customer-service workload combining full enterprise qualifications with CRM writes (`success_1`), read/recovery follow-ups (`near_failure_recovery`), and denied/short-stopped inquiries (`explicit_failure`).
3. **Conservative Upper Bound (`$0.00650840`):** Assumes 100% of incoming tasks are multi-turn Enterprise inquiries requiring full BANT analysis, memory/CRM lookups, and approved CRM writes.
4. **Hard Budget Cap:** Every task is atomically capped at `$0.05` USD via `CostTracker` (`Reserve -> Execute -> Settle`), and high-risk prompt injections are blocked prior to LLM execution (`$0.00` API cost).

| Monthly Volume | Baseline Projection (`$0.00415560` / task) | Conservative Upper Bound (`$0.00650840` / task) | Worst-Case Hard Cap (`$0.05` / task) |
| :--- | :---: | :---: | :---: |
| **100 tasks / month** | **`$0.42`** (`$0.4156`) | `$0.65` (`$0.6508`) | `$5.00` |
| **1,000 tasks / month** | **`$4.16`** (`$4.1556`) | `$6.51` (`$6.5084`) | `$50.00` |
| **10,000 tasks / month** | **`$41.56`** (`$41.5560`) | `$65.08` (`$65.0840`) | `$500.00` |

---

## 5. Cost Governance Guarantees

1. **Atomic Pre-Call Reserve & Post-Call Settle:** `CostTracker` reserves a conservative upper-bound estimate before every LLM dispatch and settles against actual `usageMetadata` after response receipt under a concurrency lock (`BEGIN IMMEDIATE` + thread lock).
2. **Dynamic `max_output_tokens` Clamping:** Remaining task budget dynamically clamps `max_output_tokens` prior to dispatch.
3. **Zero Silent Fallback & Zero Fabricated Costs:** Missing `usageMetadata` or unverified model pricing fails closed (`PricingUnavailableError` / `cost_fully_known=False`) and never fabricates `$0.00`.
