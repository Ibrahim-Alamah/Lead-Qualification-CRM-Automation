"""
SQLite Storage Layer with clear logical separation between:
- Agent Memory (memory_inquiries, memory_customer_context)
- CRM Data (crm_contacts, crm_deals, crm_notes, crm_reply_drafts)
- Audit Logs (audit_logs — schema prepared in Phase 2, full governance in Phase 3)
- Persistent Replay Protection (gateway_replay_tokens for atomic nonce/jti consumption)
"""

from app.storage.database import DatabaseError, SQLiteDatabase, SQLiteReplayStore
from app.storage.memory_store import SQLiteMemoryStore

__all__ = [
    "DatabaseError",
    "SQLiteDatabase",
    "SQLiteMemoryStore",
    "SQLiteReplayStore",
]
