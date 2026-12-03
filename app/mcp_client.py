"""
Real MCP Client (app/mcp_client.py) communicating with mcp_server/crm_mcp_server.py
over the official MCP stdio transport using ClientSession.

Owned exclusively by ToolExecutionGateway:
- Pre-checks that GatewayCallProof is supplied on EVERY tool (READ & WRITE) and
  GatewayApprovalToken is supplied on EVERY WRITE tool.
- Transports proofs and tokens over MCP to MCPServer, which performs authoritative
  cryptographic + SQLite replay verification at the execution boundary.
- Manages subprocess lifecycle cleanly via AsyncExitStack.
"""

import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from app.agent.tool_gateway import (
    GatewayApprovalToken,
    GatewayCallProof,
    PermissionDeniedError,
)
from app.config import PROJECT_ROOT

WRITE_TOOL_NAMES = {
    "create_crm_contact",
    "update_crm_contact",
    "add_crm_note",
    "save_reply_draft",
}


class MCPClientError(RuntimeError):
    """Raised when MCP transport, discovery, or tool execution encounters an error."""


class ProjectMCPClient:
    """Async MCP Client connecting to the project's crm_mcp_server over stdio."""

    def __init__(
        self,
        db_path: str,
        gateway_secret_hex: str,
        approval_secret_hex: str,
        project_root: Optional[Path] = None,
    ):
        self._db_path = str(db_path)
        self._gateway_secret_hex = gateway_secret_hex
        self._approval_secret_hex = approval_secret_hex
        self._project_root = project_root or PROJECT_ROOT
        self._exit_stack: Optional[AsyncExitStack] = None
        self._session: Optional[ClientSession] = None

    async def connect(self) -> None:
        """Spawn the MCP server subprocess and initialize the MCP ClientSession."""
        if self._session is not None:
            return

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(self._project_root)
        env["SQLITE_DB_PATH"] = self._db_path
        env["MCP_GATEWAY_SECRET_HEX"] = self._gateway_secret_hex
        env["MCP_APPROVAL_SECRET_HEX"] = self._approval_secret_hex

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_server.crm_mcp_server"],
            env=env,
            cwd=str(self._project_root),
        )

        self._exit_stack = AsyncExitStack()
        try:
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            self._session = await self._exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await self._session.initialize()
        except Exception as exc:
            await self.close()
            raise MCPClientError(f"Failed to connect to MCP Server ({type(exc).__name__}): {exc}") from exc

    async def close(self) -> None:
        """Cleanly close the MCP session and terminate the server subprocess."""
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            finally:
                self._exit_stack = None
                self._session = None

    async def __aenter__(self) -> "ProjectMCPClient":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise MCPClientError("MCPClient is not connected. Call connect() first.")
        return self._session

    async def list_tools(self) -> List[Dict[str, Any]]:
        """Discover registered tools from the connected MCP Server."""
        session = self._require_session()
        result = await session.list_tools()
        return [
            {
                "name": t.name,
                "description": t.description or "",
                "inputSchema": getattr(t, "inputSchema", None),
            }
            for t in result.tools
        ]

    def _extract_mcp_result(self, result: Any, tool_name: str) -> Dict[str, Any]:
        is_error = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
        content_items = getattr(result, "content", None) or []
        text_parts = []
        for item in content_items:
            text_val = getattr(item, "text", None)
            if text_val is not None:
                text_parts.append(text_val)
        raw_text = "\n".join(text_parts).strip()

        if is_error:
            lower = raw_text.lower()
            if any(
                marker in lower
                for marker in (
                    "permissiondeniederror",
                    "gatewaycallproof",
                    "gatewayapprovaltoken",
                    "replay detected",
                    "mismatch",
                    "expired",
                    "rejected llm-supplied",
                    "requires a valid human",
                )
            ):
                raise PermissionDeniedError(raw_text or f"MCP Server denied tool '{tool_name}'.")
            raise MCPClientError(raw_text or f"MCP Server returned error for tool '{tool_name}'.")

        if not raw_text:
            return {}
        try:
            parsed = json.loads(raw_text)
            return parsed if isinstance(parsed, dict) else {"result": parsed}
        except json.JSONDecodeError:
            return {"raw_text": raw_text}

    async def call_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        *,
        proof: Optional[GatewayCallProof],
        session_id: str,
        user_id: str,
        run_id: str,
        approval_token: Optional[GatewayApprovalToken] = None,
    ) -> Dict[str, Any]:
        """
        Authorized MCP tool invocation path.
        Pre-validates required GatewayCallProof (all tools) and GatewayApprovalToken (WRITE tools),
        then dispatches over real MCP stdio transport to MCPServer.
        """
        if proof is None:
            raise PermissionDeniedError("MCPClient refused call: missing GatewayCallProof.")
        if tool_name in WRITE_TOOL_NAMES and approval_token is None:
            raise PermissionDeniedError(f"MCPClient refused WRITE tool '{tool_name}': missing GatewayApprovalToken.")

        payload: Dict[str, Any] = {
            "arguments": arguments,
            "gateway_call_proof": proof.model_dump(),
            "session_id": session_id,
            "user_id": user_id,
            "run_id": run_id,
        }
        if tool_name in WRITE_TOOL_NAMES:
            payload["gateway_approval_token"] = approval_token.model_dump() if approval_token else None

        session = self._require_session()
        result = await session.call_tool(tool_name, arguments=payload)
        return self._extract_mcp_result(result, tool_name)

    async def call_tool_unverified_for_security_test(
        self,
        tool_name: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Raw MCP transport call used ONLY in security tests to simulate a rogue direct
        client invoking MCPServer without GatewayCallProof or GatewayApprovalToken,
        proving that MCPServer itself enforces the boundary.
        """
        session = self._require_session()
        result = await session.call_tool(tool_name, arguments=payload)
        return self._extract_mcp_result(result, tool_name)
