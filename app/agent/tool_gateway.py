"""
ToolExecutionGateway — Sole Mandatory Execution Path for ALL Agent Tools (READ & WRITE).

Security guarantees enforced at the execution boundary:
1. Every tool invocation (READ and WRITE) requires a short-lived HMAC-SHA256 signed
   GatewayCallProof bound to: tool_name, args_hash (SHA-256 of canonical JSON),
   session_id, user_id, run_id, issued_at, expires_at, and a single-use nonce
   consumed atomically to prevent replay attacks.
2. Every WRITE tool invocation additionally requires a backend-issued, HMAC-SHA256 signed,
   single-use GatewayApprovalToken bound to: tool_name, args_hash, session_id, user_id,
   run_id, issued_at, expires_at, and a unique jti consumed atomically.
3. Any approval flag or token supplied by the LLM (e.g., approval=true, approved=true,
   bypass=true, approval_token) is unconditionally rejected and stripped.
4. BoundaryVerifier is designed so Phase 2's MCPServer invokes the exact same verification
   at the server execution boundary, rejecting direct bypass calls for both READ and WRITE.
"""

import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from typing import Any, Dict, Optional, Set, Tuple, TYPE_CHECKING
from pydantic import BaseModel

from app.config import settings
from app.schemas import (
    ApprovalRequest,
    PermissionPolicy,
    ToolAccessType,
    ToolCall,
    ToolResult,
    ToolSpec,
)

if TYPE_CHECKING:
    from app.agent.tool_registry import ToolRegistry
    from app.governance.audit_log import AuditLogRepository
    from app.mcp_client import ProjectMCPClient

# Forbidden LLM-supplied approval keys that must NEVER be trusted
FORBIDDEN_LLM_APPROVAL_KEYS: Set[str] = {
    "approval",
    "approved",
    "auto_approve",
    "bypass",
    "bypass_permission",
    "approval_token",
    "gateway_approval_token",
    "gateway_call_proof",
    "force_write",
    "human_approved",
}


class PermissionDeniedError(PermissionError):
    """Raised at the execution boundary when proof, approval, or policy verification fails."""


def canonical_json(data: Dict[str, Any]) -> str:
    """Serialize a dictionary deterministically for cryptographic hashing."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_json_hash(data: Dict[str, Any]) -> str:
    """Compute SHA-256 hex digest of canonical JSON arguments."""
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def _hmac_sign(secret: bytes, message: str) -> str:
    return hmac.new(secret, message.encode("utf-8"), hashlib.sha256).hexdigest()


class GatewayCallProof(BaseModel):
    """HMAC-SHA256 signed proof binding a tool call to its exact invocation context."""
    tool_name: str
    args_hash: str
    session_id: str
    user_id: str
    run_id: str
    issued_at: float
    expires_at: float
    nonce: str
    signature: str

    def signing_payload(self) -> str:
        return canonical_json({
            "tool_name": self.tool_name,
            "args_hash": self.args_hash,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "run_id": self.run_id,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "nonce": self.nonce,
        })


class GatewayApprovalToken(BaseModel):
    """Backend-issued, HMAC-SHA256 signed, single-use human approval token for WRITE tools."""
    tool_name: str
    args_hash: str
    session_id: str
    user_id: str
    run_id: str
    issued_at: float
    expires_at: float
    jti: str
    signature: str

    def signing_payload(self) -> str:
        return canonical_json({
            "tool_name": self.tool_name,
            "args_hash": self.args_hash,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "run_id": self.run_id,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "jti": self.jti,
        })


class AtomicReplayStore:
    """Thread-safe atomic single-use nonce/jti store preventing replay attacks."""

    def __init__(self):
        self._lock = threading.Lock()
        self._consumed: Set[str] = set()

    def consume_once(self, identifier: str, expires_at: float = 0.0) -> bool:
        """Atomically marks identifier as consumed. Returns False if already used."""
        with self._lock:
            if identifier in self._consumed:
                return False
            self._consumed.add(identifier)
            return True


class BoundaryVerifier:
    """
    Execution-boundary verifier enforcing GatewayCallProof (READ & WRITE) and
    GatewayApprovalToken (WRITE). Enforced inside ToolExecutionGateway (Phase 1)
    and authoritatively inside MCPServer with SQLiteReplayStore (Phase 2).
    """

    def __init__(
        self,
        gateway_secret: bytes,
        approval_secret: bytes,
        nonce_store: Optional[Any] = None,
        jti_store: Optional[Any] = None,
    ):
        self._gateway_secret = gateway_secret
        self._approval_secret = approval_secret
        self._nonce_store = nonce_store if nonce_store is not None else AtomicReplayStore()
        self._jti_store = jti_store if jti_store is not None else AtomicReplayStore()

    def verify_call_proof(
        self,
        proof: Optional[GatewayCallProof],
        expected_tool_name: str,
        arguments: Dict[str, Any],
        expected_session_id: str,
        expected_user_id: str,
        expected_run_id: str,
        now: Optional[float] = None,
    ) -> None:
        """Strictly verifies GatewayCallProof and atomically consumes its nonce."""
        if proof is None:
            raise PermissionDeniedError("Missing GatewayCallProof: direct execution outside Gateway is forbidden.")

        required_strs = (
            proof.tool_name,
            proof.args_hash,
            proof.session_id,
            proof.user_id,
            proof.run_id,
            proof.nonce,
            proof.signature,
        )
        if any(not isinstance(v, str) or not v.strip() for v in required_strs):
            raise PermissionDeniedError("GatewayCallProof is missing required fields.")

        current_time = time.time() if now is None else now
        if proof.expires_at < current_time or proof.issued_at > proof.expires_at:
            raise PermissionDeniedError("GatewayCallProof has expired or has invalid timestamps.")

        expected_sig = _hmac_sign(self._gateway_secret, proof.signing_payload())
        if not hmac.compare_digest(proof.signature, expected_sig):
            raise PermissionDeniedError("GatewayCallProof signature verification failed.")

        if proof.tool_name != expected_tool_name:
            raise PermissionDeniedError(
                f"GatewayCallProof tool_name mismatch: expected '{expected_tool_name}', got '{proof.tool_name}'."
            )

        actual_args_hash = canonical_json_hash(arguments)
        if not hmac.compare_digest(proof.args_hash, actual_args_hash):
            raise PermissionDeniedError("GatewayCallProof args_hash mismatch: arguments were modified.")

        if proof.session_id != expected_session_id or proof.user_id != expected_user_id:
            raise PermissionDeniedError("GatewayCallProof session_id/user_id mismatch.")

        if proof.run_id != expected_run_id:
            raise PermissionDeniedError("GatewayCallProof run_id mismatch.")

        if not self._nonce_store.consume_once(proof.nonce, proof.expires_at):
            raise PermissionDeniedError("GatewayCallProof replay detected: nonce already consumed.")

    def verify_approval_token(
        self,
        token: Optional[GatewayApprovalToken],
        expected_tool_name: str,
        arguments: Dict[str, Any],
        expected_session_id: str,
        expected_user_id: str,
        expected_run_id: str,
        now: Optional[float] = None,
    ) -> None:
        """Strictly verifies GatewayApprovalToken for WRITE tools and atomically consumes its jti."""
        if token is None:
            raise PermissionDeniedError(
                f"WRITE tool '{expected_tool_name}' requires a valid human GatewayApprovalToken."
            )

        required_strs = (
            token.tool_name,
            token.args_hash,
            token.session_id,
            token.user_id,
            token.run_id,
            token.jti,
            token.signature,
        )
        if any(not isinstance(v, str) or not v.strip() for v in required_strs):
            raise PermissionDeniedError("GatewayApprovalToken is missing required fields.")

        current_time = time.time() if now is None else now
        if token.expires_at < current_time or token.issued_at > token.expires_at:
            raise PermissionDeniedError("GatewayApprovalToken has expired.")

        expected_sig = _hmac_sign(self._approval_secret, token.signing_payload())
        if not hmac.compare_digest(token.signature, expected_sig):
            raise PermissionDeniedError("GatewayApprovalToken signature verification failed.")

        if token.tool_name != expected_tool_name:
            raise PermissionDeniedError(
                f"GatewayApprovalToken tool_name mismatch: expected '{expected_tool_name}', got '{token.tool_name}'."
            )

        actual_args_hash = canonical_json_hash(arguments)
        if not hmac.compare_digest(token.args_hash, actual_args_hash):
            raise PermissionDeniedError("GatewayApprovalToken args_hash mismatch: arguments changed after approval.")

        if token.session_id != expected_session_id or token.user_id != expected_user_id:
            raise PermissionDeniedError("GatewayApprovalToken session_id/user_id mismatch.")

        if token.run_id != expected_run_id:
            raise PermissionDeniedError("GatewayApprovalToken run_id mismatch.")

        if not self._jti_store.consume_once(token.jti, token.expires_at):
            raise PermissionDeniedError("GatewayApprovalToken replay detected: jti already consumed.")


class ToolExecutionGateway:
    """
    Sole authorized gateway for executing ALL tools (READ & WRITE).
    Enforces PermissionPolicy (default: ask_on_write), strips/rejects LLM-supplied
    approval parameters, mints GatewayCallProof for every call, and mints single-use
    GatewayApprovalToken only after explicit backend human approval.
    """

    def __init__(
        self,
        tool_registry: "ToolRegistry",
        policy: PermissionPolicy = PermissionPolicy.ASK_ON_WRITE,
        proof_ttl_seconds: Optional[int] = None,
        approval_ttl_seconds: Optional[int] = None,
        gateway_secret: Optional[bytes] = None,
        approval_secret: Optional[bytes] = None,
        mcp_client: Optional["ProjectMCPClient"] = None,
        audit_log: Optional["AuditLogRepository"] = None,
    ):
        self._registry = tool_registry
        self._tool_specs = tool_registry.specs
        self._mcp_client = mcp_client
        self._audit_log = audit_log
        self.policy = policy
        self.proof_ttl_seconds = proof_ttl_seconds or settings.GATEWAY_PROOF_TTL_SECONDS
        self.approval_ttl_seconds = approval_ttl_seconds or settings.APPROVAL_TOKEN_TTL_SECONDS

        self._gateway_secret = gateway_secret or secrets.token_bytes(32)
        self._approval_secret = approval_secret or secrets.token_bytes(32)
        self.verifier = BoundaryVerifier(
            gateway_secret=self._gateway_secret,
            approval_secret=self._approval_secret,
        )
        # Bind verifier into ToolRegistry so local handlers enforce boundary checks too
        self._registry.bind_verifier(self.verifier)

        self._lock = threading.Lock()
        self._pending_approvals: Dict[str, ApprovalRequest] = {}

    @property
    def gateway_secret_hex(self) -> str:
        return self._gateway_secret.hex()

    @property
    def approval_secret_hex(self) -> str:
        return self._approval_secret.hex()

    def attach_mcp_client(self, mcp_client: "ProjectMCPClient") -> None:
        """Attach an MCPClient owned exclusively by this gateway."""
        self._mcp_client = mcp_client

    def attach_audit_log(self, audit_log: "AuditLogRepository") -> None:
        """Attach a persistent AuditLogRepository for security-critical event logging."""
        self._audit_log = audit_log

    def _audit(
        self,
        *,
        event_type: str,
        status: str,
        tool_name: str,
        session_id: str,
        user_id: str,
        run_id: str,
        args: Optional[Dict[str, Any]] = None,
        permission_decision: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        critical: bool = False,
    ) -> None:
        if self._audit_log is not None:
            self._audit_log.record_event(
                event_type=event_type,
                status=status,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                tool_name=tool_name,
                args=args,
                permission_decision=permission_decision,
                details=details,
                critical=critical,
            )

    def _mint_call_proof(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        session_id: str,
        user_id: str,
        run_id: str,
    ) -> GatewayCallProof:
        now = time.time()
        draft = GatewayCallProof(
            tool_name=tool_name,
            args_hash=canonical_json_hash(arguments),
            session_id=session_id,
            user_id=user_id,
            run_id=run_id,
            issued_at=now,
            expires_at=now + self.proof_ttl_seconds,
            nonce=secrets.token_urlsafe(24),
            signature="",
        )
        sig = _hmac_sign(self._gateway_secret, draft.signing_payload())
        return draft.model_copy(update={"signature": sig})

    def _mint_approval_token(self, req: ApprovalRequest) -> GatewayApprovalToken:
        now = time.time()
        draft = GatewayApprovalToken(
            tool_name=req.tool_name,
            args_hash=req.args_hash,
            session_id=req.session_id,
            user_id=req.user_id,
            run_id=req.run_id,
            issued_at=now,
            expires_at=now + self.approval_ttl_seconds,
            jti=f"jti_{secrets.token_urlsafe(18)}",
            signature="",
        )
        sig = _hmac_sign(self._approval_secret, draft.signing_payload())
        return draft.model_copy(update={"signature": sig})

    def _detect_and_strip_llm_approval_spoofing(self, raw_args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Detects any forbidden approval keys injected by the LLM and strips them."""
        spoofed = False
        cleaned: Dict[str, Any] = {}
        for k, v in (raw_args or {}).items():
            if k.strip().lower() in FORBIDDEN_LLM_APPROVAL_KEYS:
                spoofed = True
                continue
            cleaned[k] = v
        return cleaned, spoofed

    def requires_human_approval(self, access_type: ToolAccessType) -> bool:
        if self.policy == PermissionPolicy.ALWAYS_ASK:
            return True
        if self.policy == PermissionPolicy.ASK_ON_WRITE:
            return access_type == ToolAccessType.WRITE
        return False

    def execute_tool(
        self,
        tool_call: ToolCall,
        session_id: str,
        user_id: str,
        run_id: str,
        approval_token: Optional[GatewayApprovalToken] = None,
    ) -> Tuple[ToolResult, Optional[ApprovalRequest]]:
        """
        Execute a tool strictly through the gateway.
        Returns (ToolResult, Optional[ApprovalRequest]).
        """
        spec = self._tool_specs.get(tool_call.name)
        if spec is None or not self._registry.has_tool(tool_call.name):
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="error",
                    error=f"Tool '{tool_call.name}' is not in the allowed tool registry.",
                ),
                None,
            )

        cleaned_args, llm_spoofed = self._detect_and_strip_llm_approval_spoofing(tool_call.arguments)

        # If LLM attempted to inject approval=true or similar on a WRITE tool, explicitly reject!
        if llm_spoofed and self.requires_human_approval(spec.access_type) and approval_token is None:
            self._audit(
                event_type="unauthorized_write_blocked",
                status="denied",
                tool_name=tool_call.name,
                session_id=session_id,
                user_id=user_id,
                run_id=run_id,
                args=cleaned_args,
                permission_decision="denied_llm_spoofing",
                critical=False,
            )
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="denied",
                    error=(
                        "Rejected LLM-supplied approval parameter. "
                        "WRITE operations require explicit backend human approval."
                    ),
                ),
                None,
            )

        # Enforce ask_on_write / always_ask for WRITE tools
        if self.requires_human_approval(spec.access_type):
            if approval_token is None:
                now = time.time()
                req = ApprovalRequest(
                    request_id=f"apr_{uuid.uuid4().hex[:10]}",
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user_id,
                    tool_name=tool_call.name,
                    arguments=cleaned_args,
                    args_hash=canonical_json_hash(cleaned_args),
                    status="pending",
                    created_at=now,
                    expires_at=now + self.approval_ttl_seconds,
                    reason=f"Policy '{self.policy.value}' requires explicit human approval for WRITE tool '{tool_call.name}'.",
                )
                with self._lock:
                    self._pending_approvals[req.request_id] = req

                self._audit(
                    event_type="approval_requested",
                    status="pending_approval",
                    tool_name=tool_call.name,
                    session_id=session_id,
                    user_id=user_id,
                    run_id=run_id,
                    args=cleaned_args,
                    permission_decision="pending_human_approval",
                    details={"request_id": req.request_id},
                    critical=False,
                )

                return (
                    ToolResult(
                        tool_call_id=tool_call.id,
                        tool_name=tool_call.name,
                        status="pending_approval",
                        output={
                            "message": f"Action '{tool_call.name}' paused awaiting explicit human approval.",
                            "approval_request_id": req.request_id,
                        },
                        approval_request_id=req.request_id,
                    ),
                    req,
                )

            # Fail-closed audit check before executing a WRITE tool
            self._audit(
                event_type="write_tool_authorized",
                status="authorized",
                tool_name=tool_call.name,
                session_id=session_id,
                user_id=user_id,
                run_id=run_id,
                args=cleaned_args,
                permission_decision="approved_by_human",
                critical=True,
            )

        # Mint GatewayCallProof and delegate to boundary-enforced ToolRegistry.invoke_verified
        # (which atomically verifies GatewayCallProof for READ & WRITE and GatewayApprovalToken for WRITE)
        proof = self._mint_call_proof(
            tool_name=tool_call.name,
            arguments=cleaned_args,
            session_id=session_id,
            user_id=user_id,
            run_id=run_id,
        )
        try:
            handler_output = self._registry.invoke_verified(
                tool_name=tool_call.name,
                arguments=cleaned_args,
                proof=proof,
                session_id=session_id,
                user_id=user_id,
                run_id=run_id,
                approval_token=approval_token,
            )
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="success",
                    output=handler_output,
                ),
                None,
            )
        except PermissionDeniedError as e:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="denied",
                    error=str(e),
                ),
                None,
            )
        except Exception as e:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="error",
                    error=f"Tool execution failed ({type(e).__name__}): {str(e)}",
                ),
                None,
            )

    async def execute_tool_async(
        self,
        tool_call: ToolCall,
        session_id: str,
        user_id: str,
        run_id: str,
        approval_token: Optional[GatewayApprovalToken] = None,
    ) -> Tuple[ToolResult, Optional[ApprovalRequest]]:
        """
        Async execution path supporting real MCP Server routing when an MCPClient is attached.
        Falls back to Phase 1 local boundary-verified ToolRegistry when no MCPClient is attached.
        """
        if self._mcp_client is None:
            return self.execute_tool(
                tool_call=tool_call,
                session_id=session_id,
                user_id=user_id,
                run_id=run_id,
                approval_token=approval_token,
            )

        spec = self._tool_specs.get(tool_call.name)
        if spec is None:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="error",
                    error=f"Tool '{tool_call.name}' is not in the allowed tool registry.",
                ),
                None,
            )

        cleaned_args, llm_spoofed = self._detect_and_strip_llm_approval_spoofing(tool_call.arguments)

        if llm_spoofed and self.requires_human_approval(spec.access_type) and approval_token is None:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="denied",
                    error=(
                        "Rejected LLM-supplied approval parameter. "
                        "WRITE operations require explicit backend human approval."
                    ),
                ),
                None,
            )

        if self.requires_human_approval(spec.access_type) and approval_token is None:
            now = time.time()
            req = ApprovalRequest(
                request_id=f"apr_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                tool_name=tool_call.name,
                arguments=cleaned_args,
                args_hash=canonical_json_hash(cleaned_args),
                status="pending",
                created_at=now,
                expires_at=now + self.approval_ttl_seconds,
                reason=f"Policy '{self.policy.value}' requires explicit human approval for WRITE tool '{tool_call.name}'.",
            )
            with self._lock:
                self._pending_approvals[req.request_id] = req

            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="pending_approval",
                    output={
                        "message": f"Action '{tool_call.name}' paused awaiting explicit human approval.",
                        "approval_request_id": req.request_id,
                    },
                    approval_request_id=req.request_id,
                ),
                req,
            )

        proof = self._mint_call_proof(
            tool_name=tool_call.name,
            arguments=cleaned_args,
            session_id=session_id,
            user_id=user_id,
            run_id=run_id,
        )

        try:
            mcp_output = await self._mcp_client.call_tool(
                tool_name=tool_call.name,
                arguments=cleaned_args,
                proof=proof,
                session_id=session_id,
                user_id=user_id,
                run_id=run_id,
                approval_token=approval_token,
            )
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="success",
                    output=mcp_output,
                ),
                None,
            )
        except PermissionDeniedError as e:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="denied",
                    error=str(e),
                ),
                None,
            )
        except Exception as e:
            return (
                ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    status="error",
                    error=f"MCP tool execution failed ({type(e).__name__}): {str(e)}",
                ),
                None,
            )

    def approve_request(self, request_id: str, session_id: str, user_id: str) -> GatewayApprovalToken:
        """
        Backend-only human approval handler.
        Verifies session_id/user_id ownership and mints a signed single-use GatewayApprovalToken.
        """
        with self._lock:
            req = self._pending_approvals.get(request_id)
            if req is None:
                raise PermissionDeniedError(f"Approval request '{request_id}' not found.")
            if req.status != "pending":
                raise PermissionDeniedError(f"Approval request '{request_id}' is already '{req.status}'.")
            if time.time() > req.expires_at:
                req.status = "expired"
                raise PermissionDeniedError(f"Approval request '{request_id}' has expired.")
            if req.session_id != session_id or req.user_id != user_id:
                raise PermissionDeniedError("Session/user mismatch: unauthorized approval attempt.")
            req.status = "approved"
            token = self._mint_approval_token(req)
            self._audit(
                event_type="approval_granted",
                status="approved",
                tool_name=req.tool_name,
                session_id=session_id,
                user_id=user_id,
                run_id=req.run_id,
                permission_decision="approved",
                details={"request_id": request_id},
                critical=True,
            )
            return token

    def deny_request(self, request_id: str, session_id: str, user_id: str, reason: str = "Denied by user") -> ApprovalRequest:
        """Backend-only human denial handler."""
        with self._lock:
            req = self._pending_approvals.get(request_id)
            if req is None:
                raise PermissionDeniedError(f"Approval request '{request_id}' not found.")
            if req.session_id != session_id or req.user_id != user_id:
                raise PermissionDeniedError("Session/user mismatch: unauthorized denial attempt.")
            req.status = "denied"
            req.reason = reason
            self._audit(
                event_type="approval_denied",
                status="denied",
                tool_name=req.tool_name,
                session_id=session_id,
                user_id=user_id,
                run_id=req.run_id,
                permission_decision="denied",
                details={"request_id": request_id, "reason": reason},
                critical=False,
            )
            return req

    def get_pending_approval(self, request_id: str) -> Optional[ApprovalRequest]:
        with self._lock:
            return self._pending_approvals.get(request_id)
