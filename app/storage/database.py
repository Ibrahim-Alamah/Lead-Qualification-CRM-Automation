"""
SQLite Database Manager with logical domain separation:
1. Agent Memory: memory_inquiries, memory_customer_context
2. CRM Data: crm_contacts, crm_deals, crm_notes, crm_reply_drafts
3. Audit Logs: audit_logs (schema initialized in Phase 2; full audit system in Phase 3)
4. Security Replay Store: gateway_replay_tokens (persistent atomic nonce/jti consumption)
"""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Union


class DatabaseError(RuntimeError):
    """Sanitized SQLite storage error that never leaks sensitive internals."""


SCHEMA_SQL = """
-- ============================================================================
-- Logical Domain 1: Agent Memory
-- ============================================================================
CREATE TABLE IF NOT EXISTS memory_inquiries (
    inquiry_id TEXT PRIMARY KEY,
    customer_key TEXT NOT NULL,
    customer_email TEXT,
    customer_name TEXT,
    company TEXT,
    channel TEXT NOT NULL,
    message TEXT NOT NULL,
    intent_category TEXT,
    lead_score INTEGER,
    priority TEXT,
    summary TEXT,
    run_id TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_inquiries_key ON memory_inquiries(customer_key);
CREATE INDEX IF NOT EXISTS idx_memory_inquiries_email ON memory_inquiries(customer_email);
CREATE INDEX IF NOT EXISTS idx_memory_inquiries_company ON memory_inquiries(company);

CREATE TABLE IF NOT EXISTS memory_customer_context (
    context_id TEXT PRIMARY KEY,
    customer_key TEXT NOT NULL UNIQUE,
    email TEXT,
    name TEXT,
    company TEXT,
    last_intent TEXT,
    last_score INTEGER,
    last_priority TEXT,
    context_summary TEXT,
    inquiry_count INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_context_email ON memory_customer_context(email);
CREATE INDEX IF NOT EXISTS idx_memory_context_company ON memory_customer_context(company);

-- ============================================================================
-- Logical Domain 2: CRM Data
-- ============================================================================
CREATE TABLE IF NOT EXISTS crm_contacts (
    contact_id TEXT PRIMARY KEY,
    email TEXT UNIQUE,
    name TEXT NOT NULL,
    phone TEXT,
    company TEXT,
    role_or_title TEXT,
    priority TEXT NOT NULL DEFAULT 'Medium',
    lead_score INTEGER NOT NULL DEFAULT 0 CHECK (lead_score >= 0 AND lead_score <= 100),
    lifecycle_stage TEXT NOT NULL DEFAULT 'lead',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_crm_contacts_company ON crm_contacts(company);

CREATE TABLE IF NOT EXISTS crm_deals (
    deal_id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL,
    deal_name TEXT NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    pipeline TEXT NOT NULL DEFAULT 'default',
    deal_stage TEXT NOT NULL DEFAULT 'appointmentscheduled',
    priority TEXT NOT NULL DEFAULT 'Medium',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (contact_id) REFERENCES crm_contacts(contact_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_crm_deals_contact ON crm_deals(contact_id);

CREATE TABLE IF NOT EXISTS crm_notes (
    note_id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL,
    note_text TEXT NOT NULL,
    run_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (contact_id) REFERENCES crm_contacts(contact_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_crm_notes_contact ON crm_notes(contact_id);

CREATE TABLE IF NOT EXISTS crm_reply_drafts (
    draft_id TEXT PRIMARY KEY,
    contact_id TEXT,
    recipient_email TEXT,
    subject TEXT NOT NULL,
    draft_body TEXT NOT NULL,
    sent INTEGER NOT NULL DEFAULT 0 CHECK (sent = 0),
    run_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (contact_id) REFERENCES crm_contacts(contact_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_crm_drafts_contact ON crm_reply_drafts(contact_id);

-- ============================================================================
-- Logical Domain 3: Audit Logs (Schema prepared in Phase 2; full governance in Phase 3)
-- ============================================================================
CREATE TABLE IF NOT EXISTS audit_logs (
    log_id TEXT PRIMARY KEY,
    run_id TEXT,
    session_id TEXT,
    user_id TEXT,
    timestamp TEXT NOT NULL,
    provider TEXT,
    is_mock INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL,
    tool_name TEXT,
    sanitized_args TEXT,
    permission_decision TEXT,
    status TEXT NOT NULL,
    tokens INTEGER,
    cost_usd REAL,
    details TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_run ON audit_logs(run_id);

-- ============================================================================
-- Security Boundary: Persistent Atomic Replay Protection (nonce & jti)
-- ============================================================================
CREATE TABLE IF NOT EXISTS gateway_replay_tokens (
    token_key TEXT PRIMARY KEY,
    token_type TEXT NOT NULL CHECK (token_type IN ('nonce', 'jti')),
    consumed_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_replay_expires ON gateway_replay_tokens(expires_at);

-- ============================================================================
-- Phase 3: Atomic Cost & Budget Reservations (Reserve -> Execute -> Settle)
-- ============================================================================
CREATE TABLE IF NOT EXISTS budget_reservations (
    reservation_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    is_mock INTEGER NOT NULL DEFAULT 0,
    reserved_usd TEXT NOT NULL,
    actual_usd TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    usage_available INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'released', 'usage_unknown')),
    created_at TEXT NOT NULL,
    settled_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_budget_res_run ON budget_reservations(run_id);
"""


class SQLiteDatabase:
    """Manages SQLite connections, schema initialization, and atomic transactions."""

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize_schema()

    def connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to open SQLite database ({type(exc).__name__}).") from exc

    def initialize_schema(self) -> None:
        conn = self.connect()
        try:
            conn.executescript(SCHEMA_SQL)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to initialize SQLite schema ({type(exc).__name__}).") from exc
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Provides an atomic BEGIN IMMEDIATE transaction with automatic commit/rollback and close."""
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK;")
            raise DatabaseError(f"Database integrity constraint violated ({type(exc).__name__}).") from exc
        except sqlite3.Error as exc:
            conn.execute("ROLLBACK;")
            raise DatabaseError(f"Database transaction failed ({type(exc).__name__}).") from exc
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Provides a clean read-only connection that is always closed on exit."""
        conn = self.connect()
        try:
            yield conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database read failed ({type(exc).__name__}).") from exc
        finally:
            conn.close()


class SQLiteReplayStore:
    """
    Persistent, atomic replay-protection store backed by SQLite.
    Guarantees single-use consumption of GatewayCallProof nonces and
    GatewayApprovalToken jtis even across reconnects and process restarts.
    """

    def __init__(self, db: SQLiteDatabase, token_type: str):
        if token_type not in ("nonce", "jti"):
            raise ValueError("token_type must be 'nonce' or 'jti'")
        self._db = db
        self._token_type = token_type

    def consume_once(self, identifier: str, expires_at: float = 0.0) -> bool:
        """
        Atomically inserts the token key inside a BEGIN IMMEDIATE transaction.
        Returns True if newly consumed; False if already used (replay).
        """
        token_key = f"{self._token_type}:{identifier}"
        now = time.time()
        exp = expires_at if expires_at > 0 else (now + 3600.0)
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO gateway_replay_tokens (token_key, token_type, consumed_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_key, self._token_type, now, exp),
            )
            return cur.rowcount == 1
