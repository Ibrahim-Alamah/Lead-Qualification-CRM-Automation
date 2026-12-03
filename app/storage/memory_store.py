"""
SQLite Agent Memory Repository (Logical Domain: Agent Memory).
Manages persistent customer inquiries (memory_inquiries) and aggregated
customer context (memory_customer_context) across application restarts.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.storage.database import SQLiteDatabase


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_customer_key(
    email: Optional[str] = None,
    company: Optional[str] = None,
    name: Optional[str] = None,
) -> str:
    if email and email.strip():
        return f"email:{email.strip().lower()}"
    if company and company.strip():
        return f"company:{company.strip().lower()}"
    if name and name.strip():
        return f"name:{name.strip().lower()}"
    return f"anon:{uuid.uuid4().hex[:8]}"


class SQLiteMemoryStore:
    """Persistent Agent Memory backed by memory_inquiries and memory_customer_context."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db

    def record_inquiry(
        self,
        message: str,
        channel: str = "Website Contact Form",
        customer_email: Optional[str] = None,
        customer_name: Optional[str] = None,
        company: Optional[str] = None,
        intent_category: Optional[str] = None,
        lead_score: Optional[int] = None,
        priority: Optional[str] = None,
        summary: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persist an inbound customer inquiry and atomically upsert customer context."""
        now = _utc_now()
        inquiry_id = f"inq_{uuid.uuid4().hex[:10]}"
        email_norm = customer_email.strip().lower() if customer_email and customer_email.strip() else None
        customer_key = _normalize_customer_key(email=email_norm, company=company, name=customer_name)

        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO memory_inquiries (
                    inquiry_id, customer_key, customer_email, customer_name, company,
                    channel, message, intent_category, lead_score, priority, summary, run_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    inquiry_id,
                    customer_key,
                    email_norm,
                    customer_name,
                    company,
                    channel,
                    message,
                    intent_category,
                    lead_score,
                    priority,
                    summary,
                    run_id,
                    now,
                ),
            )

            existing = conn.execute(
                "SELECT context_id, inquiry_count FROM memory_customer_context WHERE customer_key = ?",
                (customer_key,),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE memory_customer_context
                    SET email = COALESCE(?, email),
                        name = COALESCE(?, name),
                        company = COALESCE(?, company),
                        last_intent = COALESCE(?, last_intent),
                        last_score = COALESCE(?, last_score),
                        last_priority = COALESCE(?, last_priority),
                        context_summary = COALESCE(?, context_summary),
                        inquiry_count = inquiry_count + 1,
                        updated_at = ?
                    WHERE customer_key = ?
                    """,
                    (
                        email_norm,
                        customer_name,
                        company,
                        intent_category,
                        lead_score,
                        priority,
                        summary,
                        now,
                        customer_key,
                    ),
                )
                context_id = existing["context_id"]
            else:
                context_id = f"ctx_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO memory_customer_context (
                        context_id, customer_key, email, name, company,
                        last_intent, last_score, last_priority, context_summary, inquiry_count, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        context_id,
                        customer_key,
                        email_norm,
                        customer_name,
                        company,
                        intent_category,
                        lead_score,
                        priority,
                        summary,
                        now,
                    ),
                )

        return {
            "inquiry_id": inquiry_id,
            "context_id": context_id,
            "customer_key": customer_key,
            "created_at": now,
        }

    def search_leads(self, query: str, limit: int = 10) -> Dict[str, Any]:
        """Search memory_customer_context and memory_inquiries by email, name, company, or text."""
        q = (query or "").strip().lower()
        if not q:
            return {"query": "", "contexts": [], "inquiries": [], "count": 0}

        like_pattern = f"%{q}%"
        with self._db.read_connection() as conn:
            ctx_rows = conn.execute(
                """
                SELECT context_id, customer_key, email, name, company,
                       last_intent, last_score, last_priority, context_summary, inquiry_count, updated_at
                FROM memory_customer_context
                WHERE LOWER(COALESCE(email, '')) LIKE ?
                   OR LOWER(COALESCE(name, '')) LIKE ?
                   OR LOWER(COALESCE(company, '')) LIKE ?
                   OR LOWER(COALESCE(context_summary, '')) LIKE ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (like_pattern, like_pattern, like_pattern, like_pattern, limit),
            ).fetchall()

            inq_rows = conn.execute(
                """
                SELECT inquiry_id, customer_key, customer_email, customer_name, company,
                       channel, message, intent_category, lead_score, priority, summary, run_id, created_at
                FROM memory_inquiries
                WHERE LOWER(COALESCE(customer_email, '')) LIKE ?
                   OR LOWER(COALESCE(customer_name, '')) LIKE ?
                   OR LOWER(COALESCE(company, '')) LIKE ?
                   OR LOWER(message) LIKE ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (like_pattern, like_pattern, like_pattern, like_pattern, limit),
            ).fetchall()

        contexts = [dict(r) for r in ctx_rows]
        inquiries = [dict(r) for r in inq_rows]
        return {
            "query": q,
            "contexts": contexts,
            "inquiries": inquiries,
            "count": len(contexts) + len(inquiries),
        }

    def get_customer_context(self, email: Optional[str] = None, company: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve aggregated customer context by email or company."""
        with self._db.read_connection() as conn:
            if email and email.strip():
                row = conn.execute(
                    "SELECT * FROM memory_customer_context WHERE LOWER(email) = ?",
                    (email.strip().lower(),),
                ).fetchone()
                if row:
                    return dict(row)
            if company and company.strip():
                row = conn.execute(
                    "SELECT * FROM memory_customer_context WHERE LOWER(company) = ?",
                    (company.strip().lower(),),
                ).fetchone()
                if row:
                    return dict(row)
        return None
