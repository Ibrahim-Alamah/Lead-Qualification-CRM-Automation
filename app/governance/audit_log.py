"""
Persistent AuditLog Repository (app/governance/audit_log.py) over SQLite audit_logs.

Guarantees:
1. Durable transactional writes to SQLite audit_logs (Logical Domain: Audit Logs).
2. Strict sanitization: NEVER stores API keys, passwords, HMAC signatures,
   GatewayCallProof nonces, or GatewayApprovalToken jtis/tokens.
3. Fail-closed option for security-critical events (e.g., write authorization):
   if recording a critical security audit event fails, raises AuditLogError so
   no unauthorized write can proceed silently.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.storage.database import SQLiteDatabase

SENSITIVE_KEY_MARKERS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "token",
    "signature",
    "nonce",
    "jti",
    "access_code",
    "authorization",
    "gateway_call_proof",
    "gateway_approval_token",
)

ALLOWED_NUMERIC_TOKEN_KEYS = frozenset(
    {
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "max_output_tokens",
        "total_tokens_used",
        "total_prompt_tokens",
        "total_completion_tokens",
    }
)

_SECRET_VALUE_REGEX = re.compile(r"(AIza[0-9A-Za-z\-_]{10,}|sk-[0-9A-Za-z\-_]{10,})")


class AuditLogError(RuntimeError):
    """Raised when a security-critical audit event cannot be persisted."""


def sanitize_payload(value: Any, max_str_len: int = 500) -> Any:
    """Recursively redact sensitive keys and secret-like values before logging/tracing."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        cleaned = _SECRET_VALUE_REGEX.sub("[REDACTED_SECRET]", value)
        if len(cleaned) > max_str_len:
            return cleaned[:max_str_len] + "...[truncated]"
        return cleaned
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            k_lower = str(k).strip().lower()
            if k_lower in ALLOWED_NUMERIC_TOKEN_KEYS:
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out[str(k)] = v
                else:
                    out[str(k)] = "[REDACTED]"
            elif any(marker in k_lower for marker in SENSITIVE_KEY_MARKERS):
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = sanitize_payload(v, max_str_len=max_str_len)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize_payload(item, max_str_len=max_str_len) for item in value]
    return sanitize_payload(str(value), max_str_len=max_str_len)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuditLogRepository:
    """Persistent SQLite AuditLog writer and reader (Logical Domain: Audit Logs)."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db

    def record_event(
        self,
        *,
        event_type: str,
        status: str,
        run_id: Optional[str] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        provider: Optional[str] = None,
        is_mock: bool = False,
        tool_name: Optional[str] = None,
        args: Optional[Dict[str, Any]] = None,
        permission_decision: Optional[str] = None,
        tokens: Optional[int] = None,
        cost_usd: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
        critical: bool = False,
    ) -> str:
        """
        Persist a sanitized audit event inside an atomic SQLite transaction.
        If critical=True and persistence fails, raises AuditLogError (fail-closed).
        """
        log_id = f"aud_{uuid.uuid4().hex[:12]}"
        ts = _utc_now()
        sanitized_args_json = (
            json.dumps(sanitize_payload(args), ensure_ascii=False) if args is not None else None
        )
        details_json = (
            json.dumps(sanitize_payload(details), ensure_ascii=False) if details is not None else None
        )

        try:
            with self._db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO audit_logs (
                        log_id, run_id, session_id, user_id, timestamp, provider, is_mock,
                        event_type, tool_name, sanitized_args, permission_decision,
                        status, tokens, cost_usd, details
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        log_id,
                        run_id,
                        session_id,
                        user_id,
                        ts,
                        provider,
                        1 if is_mock else 0,
                        event_type,
                        tool_name,
                        sanitized_args_json,
                        permission_decision,
                        status,
                        tokens,
                        cost_usd,
                        details_json,
                    ),
                )
            return log_id
        except Exception as exc:
            if critical:
                raise AuditLogError(f"Failed to persist security-critical audit event '{event_type}'.") from exc
            return ""

    def get_events_for_run(self, run_id: str) -> List[Dict[str, Any]]:
        """Retrieve all audit events associated with a specific run_id in chronological order."""
        with self._db.read_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs WHERE run_id = ? ORDER BY rowid ASC",
                (run_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
