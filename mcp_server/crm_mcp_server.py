"""
Real Project MCP Server (mcp_server/crm_mcp_server.py) built on the official MCP Python SDK.

Exposes all 8 approved Capstone tools (4 READ, 4 WRITE) backed by SQLite:
- READ:  search_memory_leads, search_crm_contact, get_crm_lead_history, score_lead_bant
- WRITE: create_crm_contact, update_crm_contact, add_crm_note, save_reply_draft

Security Boundary Enforcement inside MCP Server:
- Signing secrets are loaded strictly from runtime environment variables
  (MCP_GATEWAY_SECRET_HEX, MCP_APPROVAL_SECRET_HEX) — NEVER hardcoded or sent in MCP messages.
- EVERY tool (READ & WRITE) verifies GatewayCallProof (HMAC-SHA256 + tool_name + args_hash +
  session_id + user_id + run_id + issued_at/expires_at + atomic SQLite nonce consumption).
- EVERY WRITE tool additionally verifies GatewayApprovalToken (HMAC-SHA256 + tool_name +
  args_hash + session_id + user_id + run_id + expires_at + atomic SQLite jti consumption).
- Rejects any LLM-supplied approval spoofing keys inside arguments.
- save_reply_draft strictly persists a draft with sent=0 and NEVER sends external messages.
"""

import json
import os
from typing import Any, Dict, Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.agent.tool_gateway import (
    BoundaryVerifier,
    FORBIDDEN_LLM_APPROVAL_KEYS,
    GatewayApprovalToken,
    GatewayCallProof,
    PermissionDeniedError,
)
from app.config import settings
from app.crm.sqlite_mock_adapter import SQLiteMockCRMAdapter
from app.providers.mock_provider import MockProvider
from app.storage.database import SQLiteDatabase, SQLiteReplayStore
from app.storage.memory_store import SQLiteMemoryStore


def _load_runtime_verifier(db: SQLiteDatabase) -> BoundaryVerifier:
    gw_hex = os.getenv("MCP_GATEWAY_SECRET_HEX", "").strip()
    ap_hex = os.getenv("MCP_APPROVAL_SECRET_HEX", "").strip()
    if not gw_hex or not ap_hex:
        raise RuntimeError(
            "MCP Server refused to start: MCP_GATEWAY_SECRET_HEX and MCP_APPROVAL_SECRET_HEX must be set."
        )
    return BoundaryVerifier(
        gateway_secret=bytes.fromhex(gw_hex),
        approval_secret=bytes.fromhex(ap_hex),
        nonce_store=SQLiteReplayStore(db, "nonce"),
        jti_store=SQLiteReplayStore(db, "jti"),
    )


def _reject_llm_approval_keys(arguments: Dict[str, Any]) -> None:
    for k in (arguments or {}).keys():
        if str(k).strip().lower() in FORBIDDEN_LLM_APPROVAL_KEYS:
            raise PermissionDeniedError(
                "MCP Server rejected LLM-supplied approval key inside tool arguments."
            )


def _parse_proof(raw: Optional[Dict[str, Any]]) -> Optional[GatewayCallProof]:
    if raw is None:
        return None
    try:
        return GatewayCallProof.model_validate(raw)
    except Exception as exc:
        raise PermissionDeniedError(f"Malformed GatewayCallProof ({type(exc).__name__}).") from exc


def _parse_approval_token(raw: Optional[Dict[str, Any]]) -> Optional[GatewayApprovalToken]:
    if raw is None:
        return None
    try:
        return GatewayApprovalToken.model_validate(raw)
    except Exception as exc:
        raise PermissionDeniedError(f"Malformed GatewayApprovalToken ({type(exc).__name__}).") from exc


def create_crm_mcp_server(db_path: Optional[str] = None) -> MCPServer:
    """Instantiate and wire the MCPServer with SQLite storage and BoundaryVerifier."""
    resolved_db_path = db_path or os.getenv("SQLITE_DB_PATH") or settings.SQLITE_DB_PATH
    db = SQLiteDatabase(resolved_db_path)
    verifier = _load_runtime_verifier(db)
    memory_store = SQLiteMemoryStore(db)
    crm_adapter = SQLiteMockCRMAdapter(db)
    bant_scorer = MockProvider()

    mcp = MCPServer("lead-qualification-crm-mcp")

    def _verify_read(
        tool_name: str,
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]],
        session_id: str,
        user_id: str,
        run_id: str,
    ) -> None:
        try:
            _reject_llm_approval_keys(arguments)
            proof = _parse_proof(gateway_call_proof)
            verifier.verify_call_proof(
                proof=proof,
                expected_tool_name=tool_name,
                arguments=arguments,
                expected_session_id=session_id,
                expected_user_id=user_id,
                expected_run_id=run_id,
            )
        except PermissionDeniedError as exc:
            raise ToolError(f"PermissionDeniedError: {exc}") from exc

    def _verify_write(
        tool_name: str,
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]],
        gateway_approval_token: Optional[Dict[str, Any]],
        session_id: str,
        user_id: str,
        run_id: str,
    ) -> None:
        _verify_read(tool_name, arguments, gateway_call_proof, session_id, user_id, run_id)
        try:
            token = _parse_approval_token(gateway_approval_token)
            verifier.verify_approval_token(
                token=token,
                expected_tool_name=tool_name,
                arguments=arguments,
                expected_session_id=session_id,
                expected_user_id=user_id,
                expected_run_id=run_id,
            )
        except PermissionDeniedError as exc:
            raise ToolError(f"PermissionDeniedError: {exc}") from exc

    # ------------------------------------------------------------------
    # 4 READ Tools
    # ------------------------------------------------------------------

    @mcp.tool(
        name="search_memory_leads",
        description="Search persistent SQLite agent memory for prior customer inquiries and context.",
    )
    def search_memory_leads(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_read("search_memory_leads", arguments, gateway_call_proof, session_id, user_id, run_id)
        query = str(arguments.get("query", ""))
        result = memory_store.search_leads(query=query)
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="search_crm_contact",
        description="Search SQLite CRM contacts by email or company.",
    )
    def search_crm_contact(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_read("search_crm_contact", arguments, gateway_call_proof, session_id, user_id, run_id)
        result = crm_adapter.search_contact(
            email=arguments.get("email"),
            company=arguments.get("company"),
        )
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="get_crm_lead_history",
        description="Retrieve CRM contact profile, deals, notes, and saved drafts by contact_id.",
    )
    def get_crm_lead_history(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_read("get_crm_lead_history", arguments, gateway_call_proof, session_id, user_id, run_id)
        result = crm_adapter.get_lead_history(contact_id=str(arguments.get("contact_id", "")))
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="score_lead_bant",
        description="Compute structured BANT breakdown, intent category, lead score (0-100), and priority.",
    )
    def score_lead_bant(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_read("score_lead_bant", arguments, gateway_call_proof, session_id, user_id, run_id)
        msg = str(arguments.get("message", ""))
        intent = bant_scorer._classify_intent(msg)
        budget = bant_scorer._extract_budget(msg)
        timeline = bant_scorer._extract_timeline(msg)
        name, company = bant_scorer._extract_name_and_company(msg)
        score, priority, bant, rationale = bant_scorer._calculate_bant(msg, intent, budget, timeline, company)
        result = {
            "intent_category": intent.value,
            "lead_score": score,
            "priority": priority.value,
            "bant_breakdown": bant.model_dump(),
            "scoring_rationale": rationale,
            "extracted": {
                "name": name,
                "company": company,
                "email": bant_scorer._extract_email(msg),
                "budget_range": budget,
                "timeline": timeline,
            },
        }
        return json.dumps(result, ensure_ascii=False)

    # ------------------------------------------------------------------
    # 4 WRITE Tools (require GatewayCallProof + GatewayApprovalToken)
    # ------------------------------------------------------------------

    @mcp.tool(
        name="create_crm_contact",
        description="Create a new CRM contact and optional deal in SQLite (WRITE — requires human approval).",
    )
    def create_crm_contact(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        gateway_approval_token: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_write(
            "create_crm_contact", arguments, gateway_call_proof, gateway_approval_token, session_id, user_id, run_id
        )
        result = crm_adapter.create_contact(
            name=str(arguments.get("name", "")),
            email=arguments.get("email"),
            phone=arguments.get("phone"),
            company=arguments.get("company"),
            role_or_title=arguments.get("role_or_title"),
            priority=str(arguments.get("priority", "Medium")),
            lead_score=int(arguments.get("lead_score", 0)),
            deal_name=arguments.get("deal_name"),
            deal_amount=float(arguments.get("deal_amount", 0.0)),
        )
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="update_crm_contact",
        description="Update an existing CRM contact in SQLite (WRITE — requires human approval).",
    )
    def update_crm_contact(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        gateway_approval_token: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_write(
            "update_crm_contact", arguments, gateway_call_proof, gateway_approval_token, session_id, user_id, run_id
        )
        result = crm_adapter.update_contact(
            contact_id=str(arguments.get("contact_id", "")),
            name=arguments.get("name"),
            phone=arguments.get("phone"),
            company=arguments.get("company"),
            role_or_title=arguments.get("role_or_title"),
            priority=arguments.get("priority"),
            lead_score=int(arguments["lead_score"]) if arguments.get("lead_score") is not None else None,
        )
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="add_crm_note",
        description="Append BANT qualification notes to a CRM contact in SQLite (WRITE — requires human approval).",
    )
    def add_crm_note(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        gateway_approval_token: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_write(
            "add_crm_note", arguments, gateway_call_proof, gateway_approval_token, session_id, user_id, run_id
        )
        result = crm_adapter.add_note(
            contact_id=str(arguments.get("contact_id", "")),
            note=str(arguments.get("note", "")),
            run_id=run_id or None,
        )
        return json.dumps(result, ensure_ascii=False)

    @mcp.tool(
        name="save_reply_draft",
        description="Save a personalized reply draft in SQLite (WRITE — NEVER sends real emails/messages).",
    )
    def save_reply_draft(
        arguments: Dict[str, Any],
        gateway_call_proof: Optional[Dict[str, Any]] = None,
        gateway_approval_token: Optional[Dict[str, Any]] = None,
        session_id: str = "",
        user_id: str = "",
        run_id: str = "",
    ) -> str:
        _verify_write(
            "save_reply_draft", arguments, gateway_call_proof, gateway_approval_token, session_id, user_id, run_id
        )
        result = crm_adapter.save_reply_draft(
            draft_body=str(arguments.get("draft_body", "")),
            recipient_email=arguments.get("recipient_email"),
            subject=str(arguments.get("subject", "Follow-up on your inquiry")),
            contact_id=arguments.get("contact_id"),
            run_id=run_id or None,
        )
        return json.dumps(result, ensure_ascii=False)

    return mcp


def main() -> None:
    server = create_crm_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
