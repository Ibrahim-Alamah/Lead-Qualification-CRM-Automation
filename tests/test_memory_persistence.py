"""
Phase 2 SQLite Storage, CRM Adapter CRUD, Replay Persistence, and Restart Persistence Tests.
Uses isolated temporary SQLite files via pytest's tmp_path (never touches production data).
"""

import asyncio
import sqlite3
import pytest

from app.crm.sqlite_mock_adapter import SQLiteMockCRMAdapter
from app.crm_mock import _is_safe_webhook_url
from app.storage.database import DatabaseError, SQLiteDatabase, SQLiteReplayStore
from app.storage.memory_store import SQLiteMemoryStore


REQUIRED_TABLES = {
    "memory_inquiries",
    "memory_customer_context",
    "crm_contacts",
    "crm_deals",
    "crm_notes",
    "crm_reply_drafts",
    "audit_logs",
    "gateway_replay_tokens",
}


def test_sqlite_schema_creates_all_required_tables_and_logical_domains(tmp_path):
    db_file = tmp_path / "test_schema.db"
    db = SQLiteDatabase(db_file)

    with db.read_connection() as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    table_names = {r["name"] for r in rows}
    assert REQUIRED_TABLES.issubset(table_names)


def test_crm_adapter_crud_relations_and_draft_never_sent(tmp_path):
    db_file = tmp_path / "test_crm.db"
    db = SQLiteDatabase(db_file)
    crm = SQLiteMockCRMAdapter(db)

    # Create contact + deal
    created = crm.create_contact(
        name="Sarah Jenkins",
        email="s.jenkins@crestviewlogistics.com",
        company="Crestview Logistics",
        priority="High",
        lead_score=90,
        deal_amount=40000,
    )
    assert created["status"] == "created"
    cid = created["contact_id"]
    assert created["deal"] is not None
    assert created["deal"]["amount"] == 40000.0

    # Duplicate email prevention
    dup = crm.create_contact(
        name="Sarah Duplicate",
        email="S.JENKINS@CRESTVIEWLOGISTICS.COM",
        company="Crestview Logistics",
        priority="High",
        lead_score=85,
    )
    assert dup["status"] == "already_exists"
    assert dup["contact_id"] == cid

    # Search contact
    search_res = crm.search_contact(email="s.jenkins@crestviewlogistics.com")
    assert search_res["found"] is True
    assert search_res["count"] == 1

    # Update contact
    updated = crm.update_contact(contact_id=cid, priority="High", lead_score=95, role_or_title="VP of Revenue Ops")
    assert updated["status"] == "updated"
    assert updated["contact"]["lead_score"] == 95
    assert updated["contact"]["role_or_title"] == "VP of Revenue Ops"

    # Add note
    note_res = crm.add_note(contact_id=cid, note="Strong BANT fit: $40k budget, VP authority.", run_id="run_1")
    assert note_res["status"] == "note_added"

    # Save reply draft (must NEVER be sent)
    draft_res = crm.save_reply_draft(
        draft_body="Hi Sarah, thanks for reaching out...",
        recipient_email="s.jenkins@crestviewlogistics.com",
        subject="Discovery Call - Crestview Logistics",
        contact_id=cid,
        run_id="run_1",
    )
    assert draft_res["status"] == "draft_saved"
    assert draft_res["draft"]["sent"] is False

    # DB-level CHECK (sent = 0) constraint blocks marking a draft as sent
    with pytest.raises(DatabaseError):
        with db.transaction() as conn:
            conn.execute("UPDATE crm_reply_drafts SET sent = 1 WHERE draft_id = ?", (draft_res["draft"]["draft_id"],))

    # Full history check
    history = crm.get_lead_history(cid)
    assert history["found"] is True
    assert len(history["deals"]) == 1
    assert len(history["notes"]) == 1
    assert len(history["drafts"]) == 1
    assert history["drafts"][0]["sent"] == 0


def test_memory_and_crm_persistence_across_restart(tmp_path):
    db_file = tmp_path / "restart_test.db"

    # --- Session 1: Create memory + CRM data, then destroy all objects ---
    db1 = SQLiteDatabase(db_file)
    mem1 = SQLiteMemoryStore(db1)
    crm1 = SQLiteMockCRMAdapter(db1)

    mem1.record_inquiry(
        message="We need an AI lead qualification system for 45 reps, budget $40,000.",
        channel="Website Contact Form",
        customer_email="s.jenkins@crestviewlogistics.com",
        customer_name="Sarah Jenkins",
        company="Crestview Logistics",
        intent_category="Enterprise Sales",
        lead_score=90,
        priority="High",
        summary="High-priority Enterprise Sales lead from Crestview Logistics.",
        run_id="run_before_restart",
    )
    created = crm1.create_contact(
        name="Sarah Jenkins",
        email="s.jenkins@crestviewlogistics.com",
        company="Crestview Logistics",
        priority="High",
        lead_score=90,
    )
    cid = created["contact_id"]
    crm1.add_note(cid, "Initial qualification complete before restart.", run_id="run_before_restart")

    del crm1, mem1, db1

    # --- Session 2 (after restart): Re-initialize from same SQLite file ---
    db2 = SQLiteDatabase(db_file)
    mem2 = SQLiteMemoryStore(db2)
    crm2 = SQLiteMockCRMAdapter(db2)

    mem_search = mem2.search_leads("crestviewlogistics")
    assert mem_search["count"] >= 2  # 1 context + 1 inquiry
    assert mem_search["contexts"][0]["name"] == "Sarah Jenkins"
    assert mem_search["contexts"][0]["last_score"] == 90
    assert mem_search["inquiries"][0]["run_id"] == "run_before_restart"

    ctx = mem2.get_customer_context(email="s.jenkins@crestviewlogistics.com")
    assert ctx is not None
    assert ctx["inquiry_count"] == 1

    history = crm2.get_lead_history(cid)
    assert history["found"] is True
    assert history["contact"]["company"] == "Crestview Logistics"
    assert len(history["notes"]) == 1


def test_sqlite_replay_store_persists_nonce_and_jti_across_restart(tmp_path):
    db_file = tmp_path / "replay_restart.db"

    db1 = SQLiteDatabase(db_file)
    nonce_store_1 = SQLiteReplayStore(db1, "nonce")
    jti_store_1 = SQLiteReplayStore(db1, "jti")
    assert nonce_store_1.consume_once("nonce_abc_123") is True
    assert nonce_store_1.consume_once("nonce_abc_123") is False
    assert jti_store_1.consume_once("jti_xyz_789") is True
    del nonce_store_1, jti_store_1, db1

    # Re-open fresh DB instance after restart: replay MUST still be blocked
    db2 = SQLiteDatabase(db_file)
    nonce_store_2 = SQLiteReplayStore(db2, "nonce")
    jti_store_2 = SQLiteReplayStore(db2, "jti")
    assert nonce_store_2.consume_once("nonce_abc_123") is False
    assert jti_store_2.consume_once("jti_xyz_789") is False


def test_sqlite_replay_store_concurrent_atomic_nonce_and_jti_consumption(tmp_path):
    """Under concurrent threads, exactly 1 caller may consume a given nonce or jti; all others fail."""
    from concurrent.futures import ThreadPoolExecutor

    db = SQLiteDatabase(tmp_path / "replay_concurrent.db")
    nonce_store = SQLiteReplayStore(db, "nonce")
    jti_store = SQLiteReplayStore(db, "jti")

    with ThreadPoolExecutor(max_workers=8) as pool:
        nonce_results = list(pool.map(lambda _: nonce_store.consume_once("race_nonce_001"), range(12)))
        jti_results = list(pool.map(lambda _: jti_store.consume_once("race_jti_001"), range(12)))

    assert nonce_results.count(True) == 1
    assert nonce_results.count(False) == 11
    assert jti_results.count(True) == 1
    assert jti_results.count(False) == 11


def test_crm_mock_ssrf_protection():
    assert _is_safe_webhook_url("http://127.0.0.1:8000/internal") is False
    assert _is_safe_webhook_url("https://127.0.0.1/secret") is False
    assert _is_safe_webhook_url("http://169.254.169.254/latest/meta-data/") is False
    assert _is_safe_webhook_url("file:///etc/passwd") is False
