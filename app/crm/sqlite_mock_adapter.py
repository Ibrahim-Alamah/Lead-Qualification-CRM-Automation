"""
SQLite-backed CRM Simulator Adapter (Logical Domain: CRM Data).
Implements BaseCRMAdapter over crm_contacts, crm_deals, crm_notes, and crm_reply_drafts
with atomic transactions, foreign-key integrity, and duplicate email prevention.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.crm.base import BaseCRMAdapter
from app.storage.database import SQLiteDatabase


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteMockCRMAdapter(BaseCRMAdapter):
    """Persistent SQLite CRM simulator replaceable by HubSpot/Salesforce later."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db

    def search_contact(self, email: Optional[str] = None, company: Optional[str] = None) -> Dict[str, Any]:
        email_q = (email or "").strip().lower()
        company_q = (company or "").strip().lower()
        if not email_q and not company_q:
            return {"found": False, "contacts": [], "count": 0}

        clauses = []
        params = []
        if email_q:
            clauses.append("LOWER(COALESCE(email, '')) = ?")
            params.append(email_q)
        if company_q:
            clauses.append("LOWER(COALESCE(company, '')) LIKE ?")
            params.append(f"%{company_q}%")

        sql = f"SELECT * FROM crm_contacts WHERE {' OR '.join(clauses)} ORDER BY updated_at DESC"
        with self._db.read_connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()

        contacts = [dict(r) for r in rows]
        return {"found": len(contacts) > 0, "contacts": contacts, "count": len(contacts)}

    def get_lead_history(self, contact_id: str) -> Dict[str, Any]:
        cid = (contact_id or "").strip()
        if not cid:
            return {"found": False, "contact_id": cid, "contact": None, "deals": [], "notes": [], "drafts": []}

        with self._db.read_connection() as conn:
            contact_row = conn.execute(
                "SELECT * FROM crm_contacts WHERE contact_id = ?", (cid,)
            ).fetchone()
            if not contact_row:
                return {"found": False, "contact_id": cid, "contact": None, "deals": [], "notes": [], "drafts": []}

            deals = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM crm_deals WHERE contact_id = ? ORDER BY created_at DESC", (cid,)
                ).fetchall()
            ]
            notes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM crm_notes WHERE contact_id = ? ORDER BY created_at DESC", (cid,)
                ).fetchall()
            ]
            drafts = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM crm_reply_drafts WHERE contact_id = ? ORDER BY created_at DESC", (cid,)
                ).fetchall()
            ]

        return {
            "found": True,
            "contact_id": cid,
            "contact": dict(contact_row),
            "deals": deals,
            "notes": notes,
            "drafts": drafts,
        }

    def create_contact(
        self,
        name: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        company: Optional[str] = None,
        role_or_title: Optional[str] = None,
        priority: str = "Medium",
        lead_score: int = 0,
        deal_name: Optional[str] = None,
        deal_amount: float = 0.0,
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Contact name is required.")

        email_norm = email.strip().lower() if email and email.strip() else None
        score_clamped = max(0, min(100, int(lead_score)))
        lifecycle = "marketingqualifiedlead" if score_clamped >= 40 else "lead"
        now = _utc_now()

        with self._db.transaction() as conn:
            # Prevent duplicate contacts by email
            if email_norm:
                existing = conn.execute(
                    "SELECT * FROM crm_contacts WHERE LOWER(email) = ?", (email_norm,)
                ).fetchone()
                if existing:
                    return {
                        "status": "already_exists",
                        "contact_id": existing["contact_id"],
                        "contact": dict(existing),
                        "deal": None,
                    }

            contact_id = f"crm_cnt_{uuid.uuid4().hex[:8]}"
            conn.execute(
                """
                INSERT INTO crm_contacts (
                    contact_id, email, name, phone, company, role_or_title,
                    priority, lead_score, lifecycle_stage, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    contact_id,
                    email_norm,
                    clean_name,
                    phone,
                    company,
                    role_or_title,
                    priority,
                    score_clamped,
                    lifecycle,
                    now,
                    now,
                ),
            )

            deal_record = None
            if priority != "Low" or deal_name:
                deal_id = f"crm_deal_{uuid.uuid4().hex[:8]}"
                d_name = deal_name or f"{company or clean_name} - Lead Qualification"
                stage = "qualifiedtobuy" if priority == "High" else "appointmentscheduled"
                conn.execute(
                    """
                    INSERT INTO crm_deals (
                        deal_id, contact_id, deal_name, amount, pipeline,
                        deal_stage, priority, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, 'default', ?, ?, ?, ?)
                    """,
                    (deal_id, contact_id, d_name, float(deal_amount or 0.0), stage, priority, now, now),
                )
                deal_record = dict(
                    conn.execute("SELECT * FROM crm_deals WHERE deal_id = ?", (deal_id,)).fetchone()
                )

            contact_record = dict(
                conn.execute("SELECT * FROM crm_contacts WHERE contact_id = ?", (contact_id,)).fetchone()
            )

        return {
            "status": "created",
            "contact_id": contact_id,
            "contact": contact_record,
            "deal": deal_record,
        }

    def update_contact(
        self,
        contact_id: str,
        name: Optional[str] = None,
        phone: Optional[str] = None,
        company: Optional[str] = None,
        role_or_title: Optional[str] = None,
        priority: Optional[str] = None,
        lead_score: Optional[int] = None,
    ) -> Dict[str, Any]:
        cid = (contact_id or "").strip()
        if not cid:
            raise ValueError("contact_id is required.")

        now = _utc_now()
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM crm_contacts WHERE contact_id = ?", (cid,)
            ).fetchone()
            if not existing:
                return {"status": "not_found", "contact_id": cid, "contact": None}

            new_score = (
                max(0, min(100, int(lead_score)))
                if lead_score is not None
                else existing["lead_score"]
            )
            new_lifecycle = "marketingqualifiedlead" if new_score >= 40 else "lead"

            conn.execute(
                """
                UPDATE crm_contacts
                SET name = COALESCE(?, name),
                    phone = COALESCE(?, phone),
                    company = COALESCE(?, company),
                    role_or_title = COALESCE(?, role_or_title),
                    priority = COALESCE(?, priority),
                    lead_score = ?,
                    lifecycle_stage = ?,
                    updated_at = ?
                WHERE contact_id = ?
                """,
                (name, phone, company, role_or_title, priority, new_score, new_lifecycle, now, cid),
            )
            updated = dict(
                conn.execute("SELECT * FROM crm_contacts WHERE contact_id = ?", (cid,)).fetchone()
            )

        return {"status": "updated", "contact_id": cid, "contact": updated}

    def add_note(self, contact_id: str, note: str, run_id: Optional[str] = None) -> Dict[str, Any]:
        cid = (contact_id or "").strip()
        note_text = (note or "").strip()
        if not cid or not note_text:
            raise ValueError("Both contact_id and note are required.")

        now = _utc_now()
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT contact_id FROM crm_contacts WHERE contact_id = ?", (cid,)
            ).fetchone()
            if not existing:
                return {"status": "not_found", "contact_id": cid, "note": None}

            note_id = f"note_{uuid.uuid4().hex[:8]}"
            conn.execute(
                """
                INSERT INTO crm_notes (note_id, contact_id, note_text, run_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (note_id, cid, note_text, run_id, now),
            )
            note_row = dict(
                conn.execute("SELECT * FROM crm_notes WHERE note_id = ?", (note_id,)).fetchone()
            )

        return {"status": "note_added", "contact_id": cid, "note": note_row}

    def save_reply_draft(
        self,
        draft_body: str,
        recipient_email: Optional[str] = None,
        subject: str = "Follow-up on your inquiry",
        contact_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persist a draft reply to crm_reply_drafts with sent=0 (NEVER sends emails)."""
        body = (draft_body or "").strip()
        if not body:
            raise ValueError("draft_body is required.")

        now = _utc_now()
        draft_id = f"draft_{uuid.uuid4().hex[:8]}"
        email_norm = recipient_email.strip().lower() if recipient_email and recipient_email.strip() else None

        with self._db.transaction() as conn:
            resolved_cid = None
            if contact_id and contact_id.strip():
                row = conn.execute(
                    "SELECT contact_id FROM crm_contacts WHERE contact_id = ?",
                    (contact_id.strip(),),
                ).fetchone()
                if row:
                    resolved_cid = row["contact_id"]
            elif email_norm:
                row = conn.execute(
                    "SELECT contact_id FROM crm_contacts WHERE LOWER(email) = ?",
                    (email_norm,),
                ).fetchone()
                if row:
                    resolved_cid = row["contact_id"]

            conn.execute(
                """
                INSERT INTO crm_reply_drafts (
                    draft_id, contact_id, recipient_email, subject, draft_body, sent, run_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (draft_id, resolved_cid, email_norm, subject or "Follow-up on your inquiry", body, run_id, now),
            )
            draft_row = dict(
                conn.execute("SELECT * FROM crm_reply_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
            )

        draft_row["sent"] = False
        return {"status": "draft_saved", "draft": draft_row}
