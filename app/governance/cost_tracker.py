"""
CostTracker & Atomic Budget Enforcement (app/governance/cost_tracker.py).

Implements:
1. Exact USD financial arithmetic using decimal.Decimal (fixed-point 8 decimals).
2. Verified, provider+model-specific pricing table (DEFAULT_MODEL_PRICING) separated
   from calculation logic; unverified or retired models are rejected fail-closed.
3. Conservative upper-bound input token estimation covering system prompt, all messages
   (including tool_calls and tool results), and all 8 tool JSON schemas, paired with
   dynamic max_output_tokens bounding so each call fits within remaining budget.
4. Atomic SQLite-backed Reserve -> Execute -> Settle under budget_cap = $0.05 USD:
   - reserve(): atomically checks (committed + estimated_usd <= budget_cap) inside
     threading.Lock + SQLite BEGIN IMMEDIATE.
   - settle(): atomically records true actual_usd (never hidden or reduced), computes
     overage_usd and budget_cap_exceeded, formats released_usd consistently via _fmt_usd,
     and prevents double settlement.
   - release_on_failure(): atomically releases reservation on provider error/cancellation.
   - Missing TokenUsage: NEVER fabricates $0 cost; marks 'usage_unknown' and retains
     conservative reservation against the cap.
5. Strict exclusion of Mock runs (is_mock=True) from real avg cost/task.
"""

import json
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from app.schemas import TokenUsage, ToolSpec
from app.storage.database import SQLiteDatabase

USD_QUANT = Decimal("0.00000001")
ONE_MILLION = Decimal("1000000")
DEFAULT_MAX_INPUT_TOKENS_PER_CALL = 32_000


class BudgetExceededError(RuntimeError):
    """Raised before an LLM call when remaining task budget cannot cover the reservation."""


class PricingUnavailableError(RuntimeError):
    """Raised fail-closed when no verified pricing exists for the requested (provider, model)."""


@dataclass(frozen=True)
class ModelPricing:
    """Verified USD pricing per 1,000,000 tokens bound strictly to (provider, model)."""
    provider: str
    model: str
    input_price_per_1m: Decimal
    output_price_per_1m: Decimal
    pricing_source: str
    verified_at: str


# Verified official model pricing registry (separated from calculation logic).
# Retired/unavailable models (e.g. gemini-2.5-flash, gemini-2.5-pro, gemini-1.5-flash)
# are intentionally NOT listed so they fail closed via PricingUnavailableError.
# Note: OpenAI live execution remains deferred/NOT VERIFIED; its pricing entry is kept
# solely for verified unit/HTTP-Mock cost math and does NOT enable live OpenAI routing.
DEFAULT_MODEL_PRICING: Dict[Tuple[str, str], ModelPricing] = {
    ("gemini", "gemini-3.5-flash-lite"): ModelPricing(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        input_price_per_1m=Decimal("0.30"),
        output_price_per_1m=Decimal("2.50"),
        pricing_source="https://ai.google.dev/gemini-api/docs/pricing (Google Gemini API official pricing)",
        verified_at="2026-12-03",
    ),
    ("openai", "gpt-4o-mini"): ModelPricing(
        provider="openai",
        model="gpt-4o-mini",
        input_price_per_1m=Decimal("0.15"),
        output_price_per_1m=Decimal("0.60"),
        pricing_source="https://openai.com/api/pricing/ (OpenAI API official pricing; live provider deferred)",
        verified_at="2026-12-03",
    ),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _q(val: Decimal) -> Decimal:
    return val.quantize(USD_QUANT, rounding=ROUND_HALF_UP)


def _fmt_usd(val: Decimal) -> str:
    return f"{_q(val):.8f}"


def estimate_conservative_input_tokens(
    system_prompt: str,
    messages: List[Dict[str, Any]],
    tools: List[ToolSpec],
) -> int:
    """
    Conservative upper-bound input token estimator (NOT presented as an exact tokenizer count).

    Serializes the ENTIRE outbound payload — system_prompt, all messages (including
    content, assistant tool_calls, and tool results), and all tool JSON schemas — to
    UTF-8 bytes and applies a worst-case 1 token per UTF-8 byte bound plus a 256-token
    protocol framing margin. This is intentionally conservative for Arabic/UTF-8 text
    (where 1 Arabic char = 2 UTF-8 bytes) so estimated input cost safely bounds actual
    input cost when no offline model tokenizer is installed.
    """
    payload = {
        "system_prompt": system_prompt or "",
        "messages": messages or [],
        "tools": [t.model_dump() for t in (tools or [])],
    }
    serialized_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return len(serialized_bytes) + 256


class CostTracker:
    """
    Atomic SQLite-backed CostTracker implementing Reserve -> Execute -> Settle
    with Decimal precision, fail-closed pricing lookup, and concurrency safety.
    """

    def __init__(
        self,
        db: SQLiteDatabase,
        budget_cap_usd: Decimal = Decimal("0.05"),
        pricing_table: Optional[Dict[Tuple[str, str], ModelPricing]] = None,
        max_input_tokens_per_call: int = DEFAULT_MAX_INPUT_TOKENS_PER_CALL,
    ):
        self._db = db
        self.budget_cap_usd = _q(Decimal(str(budget_cap_usd)))
        self._pricing: Dict[Tuple[str, str], ModelPricing] = dict(
            pricing_table if pricing_table is not None else DEFAULT_MODEL_PRICING
        )
        self.max_input_tokens_per_call = max_input_tokens_per_call
        self._lock = threading.Lock()

    def get_pricing(self, provider: str, model: str) -> Optional[ModelPricing]:
        """Look up verified pricing strictly by (provider, model) pair."""
        return self._pricing.get(((provider or "").strip().lower(), (model or "").strip()))

    def calculate_cost_usd(self, provider: str, model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
        """Compute exact Decimal USD cost strictly from verified (provider, model) pricing."""
        pricing = self.get_pricing(provider, model)
        if pricing is None:
            raise PricingUnavailableError(
                f"No verified pricing configured for provider='{provider}', model='{model}'."
            )
        in_cost = (Decimal(prompt_tokens) / ONE_MILLION) * pricing.input_price_per_1m
        out_cost = (Decimal(completion_tokens) / ONE_MILLION) * pricing.output_price_per_1m
        return _q(in_cost + out_cost)

    def compute_safe_call_budget(
        self,
        *,
        run_id: str,
        provider: str,
        model: str,
        system_prompt: str,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        requested_max_output_tokens: int = 1024,
        is_mock: bool = False,
    ) -> Tuple[int, int, Decimal]:
        """
        Compute a conservative upper-bound reservation and dynamically shrink
        max_output_tokens if needed to fit within the remaining budget cap.

        Returns (conservative_input_tokens, effective_max_output_tokens, estimated_usd).
        Raises PricingUnavailableError (fail-closed) if (provider, model) has no verified pricing.
        Raises BudgetExceededError if input exceeds max_input_tokens_per_call or remaining budget
        cannot safely cover input + at least 1 output token.
        """
        est_input_tokens = estimate_conservative_input_tokens(system_prompt, messages, tools)
        if is_mock:
            return est_input_tokens, requested_max_output_tokens, Decimal("0.00000000")

        pricing = self.get_pricing(provider, model)
        if pricing is None:
            raise PricingUnavailableError(
                f"Fail-closed: no verified pricing for provider='{provider}', model='{model}'."
            )

        if est_input_tokens > self.max_input_tokens_per_call:
            raise BudgetExceededError(
                f"Conservative input token estimate ({est_input_tokens}) exceeds "
                f"max_input_tokens_per_call ({self.max_input_tokens_per_call})."
            )

        with self._lock:
            with self._db.read_connection() as conn:
                committed = self._get_run_committed_usd(conn, run_id)

        remaining = _q(self.budget_cap_usd - committed)
        if remaining <= Decimal("0"):
            raise BudgetExceededError(
                f"Budget exhausted for run '{run_id}': committed=${_fmt_usd(committed)}, "
                f"cap=${_fmt_usd(self.budget_cap_usd)}."
            )

        input_cost = self.calculate_cost_usd(provider, model, est_input_tokens, 0)
        if input_cost >= remaining:
            raise BudgetExceededError(
                f"Remaining budget (${_fmt_usd(remaining)}) cannot cover conservative input cost "
                f"(${_fmt_usd(input_cost)} for {est_input_tokens} est. input tokens)."
            )

        budget_for_output = remaining - input_cost
        affordable_out_tokens = int((budget_for_output * ONE_MILLION) // pricing.output_price_per_1m)
        effective_max_out = min(requested_max_output_tokens, affordable_out_tokens)
        if effective_max_out < 1:
            raise BudgetExceededError(
                f"Remaining budget (${_fmt_usd(remaining)}) cannot cover input + output tokens."
            )

        estimated_usd = self.calculate_cost_usd(provider, model, est_input_tokens, effective_max_out)
        if estimated_usd > remaining:
            raise BudgetExceededError(
                f"Estimated call cost (${_fmt_usd(estimated_usd)}) exceeds remaining budget (${_fmt_usd(remaining)})."
            )
        return est_input_tokens, effective_max_out, estimated_usd

    def _get_run_committed_usd(self, conn, run_id: str) -> Decimal:
        """
        Sum all non-released costs for a run inside an open transaction:
        - settled: actual_usd
        - reserved / usage_unknown: reserved_usd
        """
        rows = conn.execute(
            """
            SELECT status, reserved_usd, actual_usd
            FROM budget_reservations
            WHERE run_id = ? AND status IN ('reserved', 'settled', 'usage_unknown')
            """,
            (run_id,),
        ).fetchall()
        total = Decimal("0")
        for r in rows:
            if r["status"] == "settled" and r["actual_usd"] is not None:
                total += Decimal(r["actual_usd"])
            else:
                total += Decimal(r["reserved_usd"])
        return _q(total)

    def reserve(
        self,
        *,
        run_id: str,
        provider: str,
        model: str,
        estimated_usd: Decimal,
        is_mock: bool = False,
        reservation_id: Optional[str] = None,
    ) -> str:
        """
        Atomically reserve estimated_usd for a single LLM call before dispatch.
        Raises PricingUnavailableError (fail-closed) for non-mock models without verified pricing.
        Raises BudgetExceededError if (committed + estimated_usd > budget_cap_usd).
        """
        if not is_mock and self.get_pricing(provider, model) is None:
            raise PricingUnavailableError(
                f"Fail-closed: cannot reserve budget for unverified model ({provider}, {model})."
            )

        res_id = reservation_id or f"res_{uuid.uuid4().hex[:12]}"
        est = _q(Decimal("0") if is_mock else Decimal(str(estimated_usd)))
        if est < Decimal("0"):
            raise ValueError("estimated_usd cannot be negative.")

        with self._lock:
            with self._db.transaction() as conn:
                existing = conn.execute(
                    "SELECT reservation_id FROM budget_reservations WHERE reservation_id = ?",
                    (res_id,),
                ).fetchone()
                if existing is not None:
                    raise ValueError(f"Duplicate reservation_id '{res_id}' is forbidden.")

                committed = self._get_run_committed_usd(conn, run_id)
                if not is_mock and (committed + est) > self.budget_cap_usd:
                    raise BudgetExceededError(
                        f"Budget cap exceeded for run '{run_id}': committed=${_fmt_usd(committed)}, "
                        f"requested_reserve=${_fmt_usd(est)}, cap=${_fmt_usd(self.budget_cap_usd)}."
                    )

                conn.execute(
                    """
                    INSERT INTO budget_reservations (
                        reservation_id, run_id, provider, model, is_mock,
                        reserved_usd, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'reserved', ?)
                    """,
                    (res_id, run_id, provider, model, 1 if is_mock else 0, _fmt_usd(est), _utc_now()),
                )
        return res_id

    def settle(
        self,
        reservation_id: str,
        usage: TokenUsage,
    ) -> Dict[str, Any]:
        """
        Atomically settle an active reservation using actual TokenUsage and verified pricing.
        - Never reduces or hides actual_usd when actual_usd > reserved_usd.
        - Computes exact overage_usd, over_cap_usd, formatted released_usd, and budget_cap_exceeded.
        - Prevents double settlement and race conditions via Lock + BEGIN IMMEDIATE.
        """
        with self._lock:
            with self._db.transaction() as conn:
                row = conn.execute(
                    "SELECT * FROM budget_reservations WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"Reservation '{reservation_id}' not found.")
                if row["status"] != "reserved":
                    raise ValueError(
                        f"Reservation '{reservation_id}' already finalized with status '{row['status']}'."
                    )

                is_mock = bool(row["is_mock"])
                reserved = Decimal(row["reserved_usd"])
                now = _utc_now()

                if is_mock:
                    conn.execute(
                        """
                        UPDATE budget_reservations
                        SET actual_usd = '0.00000000',
                            prompt_tokens = ?,
                            completion_tokens = ?,
                            total_tokens = ?,
                            usage_available = ?,
                            status = 'settled',
                            settled_at = ?
                        WHERE reservation_id = ?
                        """,
                        (
                            usage.prompt_tokens,
                            usage.completion_tokens,
                            usage.total_tokens,
                            1 if usage.usage_available else 0,
                            now,
                            reservation_id,
                        ),
                    )
                    return {
                        "reservation_id": reservation_id,
                        "status": "settled",
                        "is_mock": True,
                        "actual_usd": Decimal("0.00000000"),
                        "reserved_usd": Decimal("0.00000000"),
                        "released_usd": "0.00000000",
                        "overage_usd": "0.00000000",
                        "over_cap_usd": "0.00000000",
                        "committed_usd": "0.00000000",
                        "actual_exceeded_reservation": False,
                        "budget_cap_exceeded": False,
                        "usage_available": usage.usage_available,
                        "cost_known": False,
                    }

                has_exact_counts = (
                    usage.usage_available
                    and usage.prompt_tokens is not None
                    and usage.completion_tokens is not None
                )
                pricing = self.get_pricing(row["provider"], row["model"])

                if not has_exact_counts or pricing is None:
                    conn.execute(
                        """
                        UPDATE budget_reservations
                        SET actual_usd = NULL,
                            prompt_tokens = ?,
                            completion_tokens = ?,
                            total_tokens = ?,
                            usage_available = 0,
                            status = 'usage_unknown',
                            settled_at = ?
                        WHERE reservation_id = ?
                        """,
                        (
                            usage.prompt_tokens,
                            usage.completion_tokens,
                            usage.total_tokens,
                            now,
                            reservation_id,
                        ),
                    )
                    committed_after = self._get_run_committed_usd(conn, row["run_id"])
                    return {
                        "reservation_id": reservation_id,
                        "status": "usage_unknown",
                        "is_mock": False,
                        "actual_usd": None,
                        "reserved_usd": reserved,
                        "reserved_usd_retained": reserved,
                        "released_usd": "0.00000000",
                        "overage_usd": "0.00000000",
                        "over_cap_usd": _fmt_usd(max(Decimal("0"), committed_after - self.budget_cap_usd)),
                        "committed_usd": _fmt_usd(committed_after),
                        "actual_exceeded_reservation": False,
                        "budget_cap_exceeded": committed_after >= self.budget_cap_usd,
                        "usage_available": False,
                        "cost_known": False,
                        "note": "Actual TokenUsage or verified pricing unavailable; cost not fabricated as $0.",
                    }

                actual = self.calculate_cost_usd(
                    provider=row["provider"],
                    model=row["model"],
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                )
                total_t = (
                    usage.total_tokens
                    if usage.total_tokens is not None
                    else (usage.prompt_tokens + usage.completion_tokens)
                )
                conn.execute(
                    """
                    UPDATE budget_reservations
                    SET actual_usd = ?,
                        prompt_tokens = ?,
                        completion_tokens = ?,
                        total_tokens = ?,
                        usage_available = 1,
                        status = 'settled',
                        settled_at = ?
                    WHERE reservation_id = ?
                    """,
                    (
                        _fmt_usd(actual),
                        usage.prompt_tokens,
                        usage.completion_tokens,
                        total_t,
                        now,
                        reservation_id,
                    ),
                )

                committed_after = self._get_run_committed_usd(conn, row["run_id"])
                overage = _q(max(Decimal("0"), actual - reserved))
                released = _q(max(Decimal("0"), reserved - actual))
                over_cap = _q(max(Decimal("0"), committed_after - self.budget_cap_usd))

                return {
                    "reservation_id": reservation_id,
                    "status": "settled",
                    "is_mock": False,
                    "actual_usd": actual,
                    "reserved_usd": reserved,
                    "released_usd": _fmt_usd(released),
                    "overage_usd": _fmt_usd(overage),
                    "over_cap_usd": _fmt_usd(over_cap),
                    "committed_usd": _fmt_usd(committed_after),
                    "actual_exceeded_reservation": actual > reserved,
                    "budget_cap_exceeded": committed_after >= self.budget_cap_usd,
                    "usage_available": True,
                    "cost_known": True,
                }

    def release_on_failure(self, reservation_id: str) -> bool:
        """Atomically release an active reservation when an LLM call fails or is cancelled."""
        with self._lock:
            with self._db.transaction() as conn:
                cur = conn.execute(
                    """
                    UPDATE budget_reservations
                    SET status = 'released', settled_at = ?
                    WHERE reservation_id = ? AND status = 'reserved'
                    """,
                    (_utc_now(), reservation_id),
                )
                return cur.rowcount == 1

    def get_run_cost_summary(self, run_id: str) -> Dict[str, Any]:
        """Return detailed cost & usage breakdown for a run, distinguishing known vs unknown cost."""
        with self._db.read_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM budget_reservations WHERE run_id = ? ORDER BY rowid ASC",
                (run_id,),
            ).fetchall()

        known_usd = Decimal("0")
        active_reserved_usd = Decimal("0")
        unknown_usage_calls = 0
        mock_calls = 0
        live_calls = 0
        total_prompt = 0
        total_completion = 0

        for r in rows:
            if r["status"] == "released":
                continue
            if r["is_mock"]:
                mock_calls += 1
            else:
                live_calls += 1
            if r["prompt_tokens"] is not None:
                total_prompt += int(r["prompt_tokens"])
            if r["completion_tokens"] is not None:
                total_completion += int(r["completion_tokens"])

            if r["status"] == "settled" and r["actual_usd"] is not None and not r["is_mock"]:
                known_usd += Decimal(r["actual_usd"])
            elif r["status"] == "reserved":
                active_reserved_usd += Decimal(r["reserved_usd"])
            elif r["status"] == "usage_unknown":
                unknown_usage_calls += 1
                active_reserved_usd += Decimal(r["reserved_usd"])

        committed = _q(known_usd + active_reserved_usd)
        remaining = _q(max(Decimal("0"), self.budget_cap_usd - committed))
        return {
            "run_id": run_id,
            "budget_cap_usd": _fmt_usd(self.budget_cap_usd),
            "known_spent_usd": _fmt_usd(known_usd),
            "reserved_or_held_usd": _fmt_usd(active_reserved_usd),
            "committed_usd": _fmt_usd(committed),
            "remaining_usd": _fmt_usd(remaining),
            "budget_cap_exceeded": committed >= self.budget_cap_usd,
            "cost_fully_known": (unknown_usage_calls == 0 and mock_calls == 0 and live_calls > 0),
            "unknown_usage_calls": unknown_usage_calls,
            "live_calls": live_calls,
            "mock_calls": mock_calls,
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": total_completion,
        }

    def get_real_average_cost_per_task(self) -> Dict[str, Any]:
        """Compute real avg cost/task strictly from settled NON-MOCK runs with known costs."""
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT run_id, actual_usd
                FROM budget_reservations
                WHERE is_mock = 0 AND status = 'settled' AND actual_usd IS NOT NULL
                """
            ).fetchall()

        per_run: Dict[str, Decimal] = {}
        for r in rows:
            per_run[r["run_id"]] = per_run.get(r["run_id"], Decimal("0")) + Decimal(r["actual_usd"])

        if not per_run:
            return {"real_runs_count": 0, "avg_cost_per_task_usd": None}

        total = sum(per_run.values(), Decimal("0"))
        avg = _q(total / Decimal(len(per_run)))
        return {
            "real_runs_count": len(per_run),
            "total_real_cost_usd": _fmt_usd(total),
            "avg_cost_per_task_usd": _fmt_usd(avg),
        }
