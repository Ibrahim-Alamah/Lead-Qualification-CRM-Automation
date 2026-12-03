"""
Tool Registry defining the 8 official approved Capstone tools (4 READ, 4 WRITE).
In Phase 1, provides clean in-memory handlers so Agent Loop, Tool Calling, and
ToolExecutionGateway can be verified end-to-end without introducing Phase 2 SQLite/MCP yet.
"""

import uuid
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING
from app.providers.mock_provider import MockProvider
from app.schemas import ToolAccessType, ToolSpec

if TYPE_CHECKING:
    from app.agent.tool_gateway import BoundaryVerifier, GatewayApprovalToken, GatewayCallProof

APPROVED_TOOL_NAMES: List[str] = [
    "search_memory_leads",
    "search_crm_contact",
    "get_crm_lead_history",
    "score_lead_bant",
    "create_crm_contact",
    "update_crm_contact",
    "add_crm_note",
    "save_reply_draft",
]


class ToolRegistry:
    """
    Registry holding the allowed ToolSpecs and boundary-protected handlers.
    Raw handlers are NEVER exposed publicly; every invocation (READ or WRITE)
    must pass through invoke_verified() with a valid GatewayCallProof (and
    GatewayApprovalToken for WRITE) verified by the bound BoundaryVerifier.
    """

    def __init__(self):
        self._specs: Dict[str, ToolSpec] = {}
        self._raw_handlers: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}
        self._verifier: Optional["BoundaryVerifier"] = None

    def register(self, spec: ToolSpec, handler: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
        self._specs[spec.name] = spec
        self._raw_handlers[spec.name] = handler

    def bind_verifier(self, verifier: "BoundaryVerifier") -> None:
        """Bind the gateway's BoundaryVerifier to enforce execution-boundary checks."""
        if self._verifier is not None and self._verifier is not verifier:
            from app.agent.tool_gateway import PermissionDeniedError
            raise PermissionDeniedError("ToolRegistry is already bound to a BoundaryVerifier.")
        self._verifier = verifier

    @property
    def specs(self) -> Dict[str, ToolSpec]:
        return dict(self._specs)

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self._specs and tool_name in self._raw_handlers

    def list_specs(self) -> List[ToolSpec]:
        return list(self._specs.values())

    def invoke_verified(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        *,
        proof: Optional["GatewayCallProof"],
        session_id: str,
        user_id: str,
        run_id: str,
        approval_token: Optional["GatewayApprovalToken"] = None,
    ) -> Dict[str, Any]:
        """
        Execution-boundary entry point for all READ and WRITE tools.
        Refuses execution if unbound, if GatewayCallProof is missing/invalid,
        or (for WRITE tools) if GatewayApprovalToken is missing/invalid.
        """
        from app.agent.tool_gateway import PermissionDeniedError

        if self._verifier is None:
            raise PermissionDeniedError(
                "Direct tool execution outside ToolExecutionGateway is forbidden (no bound verifier)."
            )

        spec = self._specs.get(tool_name)
        handler = self._raw_handlers.get(tool_name)
        if spec is None or handler is None:
            raise KeyError(f"Tool '{tool_name}' is not registered.")

        # Enforce GatewayCallProof on ALL tools (READ & WRITE) at the execution boundary
        self._verifier.verify_call_proof(
            proof=proof,
            expected_tool_name=tool_name,
            arguments=arguments,
            expected_session_id=session_id,
            expected_user_id=user_id,
            expected_run_id=run_id,
        )

        # Enforce GatewayApprovalToken on ALL WRITE tools at the execution boundary
        if spec.access_type == ToolAccessType.WRITE:
            self._verifier.verify_approval_token(
                token=approval_token,
                expected_tool_name=tool_name,
                arguments=arguments,
                expected_session_id=session_id,
                expected_user_id=user_id,
                expected_run_id=run_id,
            )

        return handler(arguments)


def build_default_phase1_registry() -> ToolRegistry:
    """
    Constructs the Phase 1 registry with all 8 official Capstone tools backed by
    lightweight in-memory state (replaced by SQLite + MCP in Phase 2).
    """
    registry = ToolRegistry()
    scorer = MockProvider()

    # Phase 1 transient in-memory stores (no SQLite in Phase 1)
    memory_records: List[Dict[str, Any]] = []
    crm_contacts: Dict[str, Dict[str, Any]] = {}
    crm_notes: Dict[str, List[Dict[str, Any]]] = {}
    reply_drafts: List[Dict[str, Any]] = []

    # 1. search_memory_leads (READ)
    def _search_memory(args: Dict[str, Any]) -> Dict[str, Any]:
        query = str(args.get("query", "")).strip().lower()
        matches = [r for r in memory_records if query and query in str(r).lower()]
        return {"query": query, "matches": matches, "count": len(matches)}

    registry.register(
        ToolSpec(
            name="search_memory_leads",
            description="Search prior customer inquiries and context in agent memory by email, name, or company.",
            access_type=ToolAccessType.READ,
            parameters_schema={
                "type": "OBJECT",
                "properties": {"query": {"type": "STRING", "description": "Email, name, or company to search"}},
                "required": ["query"],
            },
        ),
        _search_memory,
    )

    # 2. search_crm_contact (READ)
    def _search_crm(args: Dict[str, Any]) -> Dict[str, Any]:
        email = str(args.get("email", "")).strip().lower()
        company = str(args.get("company", "")).strip().lower()
        found = []
        for c in crm_contacts.values():
            if (email and email == str(c.get("email", "")).lower()) or (
                company and company in str(c.get("company", "")).lower()
            ):
                found.append(c)
        return {"found": len(found) > 0, "contacts": found}

    registry.register(
        ToolSpec(
            name="search_crm_contact",
            description="Search CRM contacts by email or company to check whether a prospect already exists.",
            access_type=ToolAccessType.READ,
            parameters_schema={
                "type": "OBJECT",
                "properties": {
                    "email": {"type": "STRING"},
                    "company": {"type": "STRING"},
                },
            },
        ),
        _search_crm,
    )

    # 3. get_crm_lead_history (READ)
    def _get_crm_history(args: Dict[str, Any]) -> Dict[str, Any]:
        contact_id = str(args.get("contact_id", "")).strip()
        contact = crm_contacts.get(contact_id)
        if not contact:
            return {"found": False, "contact_id": contact_id, "notes": []}
        return {"found": True, "contact": contact, "notes": crm_notes.get(contact_id, [])}

    registry.register(
        ToolSpec(
            name="get_crm_lead_history",
            description="Retrieve full CRM profile and prior qualification notes for a contact ID.",
            access_type=ToolAccessType.READ,
            parameters_schema={
                "type": "OBJECT",
                "properties": {"contact_id": {"type": "STRING"}},
                "required": ["contact_id"],
            },
        ),
        _get_crm_history,
    )

    # 4. score_lead_bant (READ)
    def _score_bant(args: Dict[str, Any]) -> Dict[str, Any]:
        msg = str(args.get("message", ""))
        intent = scorer._classify_intent(msg)
        budget = scorer._extract_budget(msg)
        timeline = scorer._extract_timeline(msg)
        name, company = scorer._extract_name_and_company(msg)
        score, priority, bant, rationale = scorer._calculate_bant(msg, intent, budget, timeline, company)
        return {
            "intent_category": intent.value,
            "lead_score": score,
            "priority": priority.value,
            "bant_breakdown": bant.model_dump(),
            "scoring_rationale": rationale,
            "extracted": {
                "name": name,
                "company": company,
                "email": scorer._extract_email(msg),
                "budget_range": budget,
                "timeline": timeline,
            },
        }

    registry.register(
        ToolSpec(
            name="score_lead_bant",
            description="Compute structured BANT breakdown, intent category, lead score (0-100), and priority.",
            access_type=ToolAccessType.READ,
            parameters_schema={
                "type": "OBJECT",
                "properties": {"message": {"type": "STRING"}},
                "required": ["message"],
            },
        ),
        _score_bant,
    )

    # 5. create_crm_contact (WRITE)
    def _create_crm_contact(args: Dict[str, Any]) -> Dict[str, Any]:
        cid = f"crm_cnt_{uuid.uuid4().hex[:8]}"
        record = {"contact_id": cid, **args}
        crm_contacts[cid] = record
        crm_notes.setdefault(cid, [])
        return {"status": "created", "contact_id": cid, "contact": record}

    registry.register(
        ToolSpec(
            name="create_crm_contact",
            description="Create a new CRM contact record (WRITE — requires explicit human approval).",
            access_type=ToolAccessType.WRITE,
            parameters_schema={
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "email": {"type": "STRING"},
                    "company": {"type": "STRING"},
                    "priority": {"type": "STRING"},
                    "lead_score": {"type": "INTEGER"},
                },
                "required": ["name"],
            },
        ),
        _create_crm_contact,
    )

    # 6. update_crm_contact (WRITE)
    def _update_crm_contact(args: Dict[str, Any]) -> Dict[str, Any]:
        cid = str(args.get("contact_id", "")).strip()
        if cid not in crm_contacts:
            return {"status": "not_found", "contact_id": cid}
        crm_contacts[cid].update({k: v for k, v in args.items() if k != "contact_id"})
        return {"status": "updated", "contact_id": cid, "contact": crm_contacts[cid]}

    registry.register(
        ToolSpec(
            name="update_crm_contact",
            description="Update an existing CRM contact record (WRITE — requires explicit human approval).",
            access_type=ToolAccessType.WRITE,
            parameters_schema={
                "type": "OBJECT",
                "properties": {
                    "contact_id": {"type": "STRING"},
                    "priority": {"type": "STRING"},
                    "lead_score": {"type": "INTEGER"},
                },
                "required": ["contact_id"],
            },
        ),
        _update_crm_contact,
    )

    # 7. add_crm_note (WRITE)
    def _add_crm_note(args: Dict[str, Any]) -> Dict[str, Any]:
        cid = str(args.get("contact_id", "")).strip()
        note = {"note_id": f"note_{uuid.uuid4().hex[:8]}", "text": str(args.get("note", ""))}
        crm_notes.setdefault(cid, []).append(note)
        return {"status": "note_added", "contact_id": cid, "note": note}

    registry.register(
        ToolSpec(
            name="add_crm_note",
            description="Append BANT qualification notes to a CRM contact record (WRITE — requires explicit human approval).",
            access_type=ToolAccessType.WRITE,
            parameters_schema={
                "type": "OBJECT",
                "properties": {
                    "contact_id": {"type": "STRING"},
                    "note": {"type": "STRING"},
                },
                "required": ["contact_id", "note"],
            },
        ),
        _add_crm_note,
    )

    # 8. save_reply_draft (WRITE — drafts ONLY, never sends emails)
    def _save_reply_draft(args: Dict[str, Any]) -> Dict[str, Any]:
        draft = {
            "draft_id": f"draft_{uuid.uuid4().hex[:8]}",
            "recipient_email": args.get("recipient_email", ""),
            "subject": args.get("subject", ""),
            "draft_body": args.get("draft_body", ""),
            "sent": False,  # Sending external messages is strictly prohibited
        }
        reply_drafts.append(draft)
        return {"status": "draft_saved", "draft": draft}

    registry.register(
        ToolSpec(
            name="save_reply_draft",
            description="Save a personalized draft reply for human review (WRITE — never sends real emails).",
            access_type=ToolAccessType.WRITE,
            parameters_schema={
                "type": "OBJECT",
                "properties": {
                    "recipient_email": {"type": "STRING"},
                    "subject": {"type": "STRING"},
                    "draft_body": {"type": "STRING"},
                },
                "required": ["draft_body"],
            },
        ),
        _save_reply_draft,
    )

    return registry
