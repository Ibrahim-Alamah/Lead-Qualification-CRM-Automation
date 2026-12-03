"""
CLI Lead Qualification & CRM Autonomous Agent Demo Script (Local Diagnostics).
Runs the real AgentOrchestrator + ToolExecutionGateway + MCP Server + SQLite Memory
with interactive human Approve/Deny prompts for WRITE tools under ask_on_write.
"""

import argparse
import asyncio
import io
import json
import sys
from decimal import Decimal
from pathlib import Path

# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import ToolExecutionGateway
from app.agent.tool_registry import build_default_phase1_registry
from app.config import PROJECT_ROOT, settings
from app.governance.audit_log import AuditLogRepository
from app.governance.cost_tracker import CostTracker
from app.llm_router import LLMRouter
from app.mcp_client import ProjectMCPClient
from app.schemas import PermissionPolicy
from app.storage.database import SQLiteDatabase
from app.storage.memory_store import SQLiteMemoryStore


async def run_agent_cli(
    message: str,
    channel: str = "CLI Terminal",
    use_mock: bool = True,
    auto_approve: bool = False,
    db_path: str = "",
    traces_dir: str = "",
):
    resolved_db = db_path or settings.SQLITE_DB_PATH
    resolved_traces = traces_dir if traces_dir else (None if use_mock else settings.TRACES_DIR)
    db = SQLiteDatabase(resolved_db)
    memory_store = SQLiteMemoryStore(db)
    audit_log = AuditLogRepository(db)
    cost_tracker = CostTracker(db, budget_cap_usd=Decimal(str(settings.AGENT_BUDGET_CAP_USD)))

    router = LLMRouter(use_mock=use_mock, is_production=False, enable_openai_fallback=False)
    registry = build_default_phase1_registry()
    gateway = ToolExecutionGateway(
        tool_registry=registry,
        policy=PermissionPolicy(settings.AGENT_PERMISSION_POLICY),
        audit_log=audit_log,
    )
    orchestrator = AgentOrchestrator(
        llm_router=router,
        tool_registry=registry,
        tool_gateway=gateway,
        memory_store=memory_store,
        audit_log=audit_log,
        cost_tracker=cost_tracker,
        traces_dir=resolved_traces,
    )

    session_id = "cli_session"
    user_id = "cli_user"

    print("\n" + "=" * 70)
    print("   AUTONOMOUS LEAD QUALIFICATION & CRM AGENT — CLI DEMO")
    print("=" * 70)
    print(f"[*] Mode    : {'MOCK (Local Test)' if use_mock else f'GEMINI LIVE ({settings.GEMINI_MODEL})'}")
    print(f"[*] Channel : {channel}")
    print(f"[*] Inquiry : \"{message.strip()}\"\n")

    async with ProjectMCPClient(
        db_path=resolved_db,
        gateway_secret_hex=gateway.gateway_secret_hex,
        approval_secret_hex=gateway.approval_secret_hex,
    ) as mcp_client:
        gateway.attach_mcp_client(mcp_client)
        result = await orchestrator.run(
            message=message,
            channel=channel,
            session_id=session_id,
            user_id=user_id,
        )

        if result.status == "pending_approval" and result.pending_approvals:
            print("\n[!] Human approval required (ask_on_write):")
            approved_tokens = {}
            denied_tools = {}
            for req in result.pending_approvals:
                print(f"    -> WRITE Tool: {req.tool_name} | Args: {json.dumps(req.arguments, ensure_ascii=False)}")
                if auto_approve:
                    decision = "y"
                else:
                    decision = input(f"    Approve '{req.tool_name}'? [y/N]: ").strip().lower()
                if decision == "y":
                    approved_tokens[req.tool_name] = gateway.approve_request(
                        req.request_id, session_id=session_id, user_id=user_id
                    )
                else:
                    gateway.deny_request(req.request_id, session_id=session_id, user_id=user_id)
                    denied_tools[req.tool_name] = "Denied in CLI."

            result = await orchestrator.resume_after_approval(
                run_id=result.run_id,
                approved_tokens=approved_tokens,
                denied_tools=denied_tools,
            )

    print("\n" + "-" * 70)
    print(f"[#] Status      : {result.status.upper()} ({result.termination_reason.value})")
    print(f"[#] Run ID      : {result.run_id}")
    print(f"[#] Turns/Calls : {result.turns_executed} / {result.llm_calls_made} | Tokens: {result.total_tokens_used}")
    print("-" * 70)
    if result.final_answer:
        print(result.final_answer)
    if result.error:
        print(f"[ERROR] {result.error}")
    print("=" * 70 + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous Lead Qualification Agent CLI")
    parser.add_argument("--message", "-m", type=str, help="Raw customer inquiry message")
    parser.add_argument("--channel", "-c", type=str, default="CLI Terminal", help="Source channel")
    parser.add_argument("--sample", "-s", type=int, choices=[1, 2, 3, 4, 5, 6], help="Sample index (1-6) from data/sample_leads.json")
    parser.add_argument("--mode", choices=["mock", "gemini"], default="mock", help="Execution mode (default: mock)")
    parser.add_argument("--approve-all", action="store_true", help="Auto-approve WRITE tools in local CLI test")
    parser.add_argument("--db", type=str, default="", help="Optional custom SQLite DB path")
    parser.add_argument("--traces-dir", type=str, default="", help="Optional traces directory (disabled by default in mock mode)")
    args = parser.parse_args()

    samples_file = PROJECT_ROOT / "data" / "sample_leads.json"
    with open(samples_file, "r", encoding="utf-8") as f:
        samples = json.load(f)

    if args.sample:
        sample = samples[args.sample - 1]
        message = sample["message"]
        channel = sample.get("channel", args.channel)
    elif args.message:
        message = args.message
        channel = args.channel
    else:
        message = samples[0]["message"]
        channel = samples[0].get("channel", args.channel)

    asyncio.run(
        run_agent_cli(
            message=message,
            channel=channel,
            use_mock=(args.mode == "mock"),
            auto_approve=args.approve_all,
            db_path=args.db,
            traces_dir=args.traces_dir,
        )
    )


if __name__ == "__main__":
    main()
