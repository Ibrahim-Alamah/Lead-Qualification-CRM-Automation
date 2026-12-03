"""
Phase 2 Real MCP Server & MCP Client Integration Tests.

Spawns the REAL mcp_server/crm_mcp_server.py subprocess over stdio using ProjectMCPClient:
1. Discovers all 8 approved tools via real MCP list_tools.
2. Verifies MCP Server rejects direct unverified READ & WRITE calls without GatewayCallProof.
3. Verifies MCP Server rejects WRITE calls without GatewayApprovalToken, with wrong run_id,
   with tampered args_hash, with expired proof, or with LLM-supplied approval=true.
4. Verifies persistent SQLite replay protection: reusing a nonce or jti FAILS even after
   disconnecting and spawning a fresh MCP Server subprocess against the same SQLite DB.
5. Verifies full AgentOrchestrator + ToolExecutionGateway + Real MCP + SQLite Memory
   End-to-End across a complete restart (using local MockProvider — zero live LLM calls).
"""

import asyncio
import time
import pytest

from app.agent.orchestrator import AgentOrchestrator
from app.agent.tool_gateway import PermissionDeniedError, ToolExecutionGateway
from app.agent.tool_registry import APPROVED_TOOL_NAMES, build_default_phase1_registry
from app.llm_router import LLMRouter
from app.mcp_client import ProjectMCPClient
from app.schemas import PermissionPolicy, TerminationReason, ToolCall
from app.storage.database import SQLiteDatabase
from app.storage.memory_store import SQLiteMemoryStore


def test_mcp_server_discovery_and_boundary_security(tmp_path):
    db_file = tmp_path / "mcp_security.db"
    reg = build_default_phase1_registry()
    gw = ToolExecutionGateway(reg, policy=PermissionPolicy.ASK_ON_WRITE, proof_ttl_seconds=60, approval_ttl_seconds=60)

    async def _run():
        async with ProjectMCPClient(
            db_path=str(db_file),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as client:
            gw.attach_mcp_client(client)

            # 1. Tool discovery returns exact 8 approved tools
            discovered = await client.list_tools()
            discovered_names = {t["name"] for t in discovered}
            assert discovered_names == set(APPROVED_TOOL_NAMES)
            assert len(discovered) == 8

            # 2. Rogue direct READ call to MCPServer WITHOUT GatewayCallProof -> REJECTED
            with pytest.raises(PermissionDeniedError):
                await client.call_tool_unverified_for_security_test(
                    "search_memory_leads",
                    {"arguments": {"query": "test"}, "session_id": "s1", "user_id": "u1", "run_id": "r1"},
                )

            # 3. Rogue direct WRITE call to MCPServer WITHOUT GatewayCallProof -> REJECTED
            with pytest.raises(PermissionDeniedError):
                await client.call_tool_unverified_for_security_test(
                    "create_crm_contact",
                    {"arguments": {"name": "Hacker"}, "session_id": "s1", "user_id": "u1", "run_id": "r1"},
                )

            # 4. Direct WRITE with valid GatewayCallProof but NO GatewayApprovalToken -> REJECTED by MCPServer
            w_args = {"name": "NoApproval"}
            valid_proof = gw._mint_call_proof("create_crm_contact", w_args, "s1", "u1", "r1")
            with pytest.raises(PermissionDeniedError):
                await client.call_tool_unverified_for_security_test(
                    "create_crm_contact",
                    {
                        "arguments": w_args,
                        "gateway_call_proof": valid_proof.model_dump(),
                        "gateway_approval_token": None,
                        "session_id": "s1",
                        "user_id": "u1",
                        "run_id": "r1",
                    },
                )

            # 5. Direct WRITE with LLM-supplied approval=true inside arguments -> REJECTED by MCPServer
            spoof_args = {"name": "Spoofed", "approval": True}
            spoof_proof = gw._mint_call_proof("create_crm_contact", spoof_args, "s1", "u1", "r1")
            with pytest.raises(PermissionDeniedError):
                await client.call_tool_unverified_for_security_test(
                    "create_crm_contact",
                    {
                        "arguments": spoof_args,
                        "gateway_call_proof": spoof_proof.model_dump(),
                        "session_id": "s1",
                        "user_id": "u1",
                        "run_id": "r1",
                    },
                )

            # 6. Expired GatewayCallProof -> REJECTED by MCPServer
            r_args = {"query": "sarah"}
            expired_proof = gw._mint_call_proof("search_memory_leads", r_args, "s1", "u1", "r1").model_copy(
                update={"expires_at": time.time() - 10}
            )
            with pytest.raises(PermissionDeniedError):
                await client.call_tool(
                    "search_memory_leads",
                    r_args,
                    proof=expired_proof,
                    session_id="s1",
                    user_id="u1",
                    run_id="r1",
                )

            # 7. Tampered arguments (args_hash mismatch) -> REJECTED by MCPServer
            orig_proof = gw._mint_call_proof("search_memory_leads", {"query": "orig"}, "s1", "u1", "r1")
            with pytest.raises(PermissionDeniedError):
                await client.call_tool(
                    "search_memory_leads",
                    {"query": "tampered"},
                    proof=orig_proof,
                    session_id="s1",
                    user_id="u1",
                    run_id="r1",
                )

            # 7b. Forged signature, wrong tool_name, wrong session_id/user_id -> REJECTED by MCPServer
            forged_proof = gw._mint_call_proof("search_memory_leads", r_args, "s1", "u1", "r1").model_copy(
                update={"signature": "0" * 64}
            )
            with pytest.raises(PermissionDeniedError):
                await client.call_tool("search_memory_leads", r_args, proof=forged_proof, session_id="s1", user_id="u1", run_id="r1")

            wrong_tool_proof = gw._mint_call_proof("search_crm_contact", r_args, "s1", "u1", "r1")
            with pytest.raises(PermissionDeniedError):
                await client.call_tool("search_memory_leads", r_args, proof=wrong_tool_proof, session_id="s1", user_id="u1", run_id="r1")

            wrong_sess_proof = gw._mint_call_proof("search_memory_leads", r_args, "s_other", "u1", "r1")
            with pytest.raises(PermissionDeniedError):
                await client.call_tool("search_memory_leads", r_args, proof=wrong_sess_proof, session_id="s1", user_id="u1", run_id="r1")

            # 8. Valid READ through ToolExecutionGateway -> MCP -> SQLite SUCCEEDS
            read_res, req = await gw.execute_tool_async(
                ToolCall(id="tc_r1", name="search_memory_leads", arguments={"query": "nobody"}),
                session_id="s1",
                user_id="u1",
                run_id="r1",
            )
            assert read_res.status == "success"
            assert req is None
            assert read_res.output["count"] == 0

            # 9. WRITE without approval pauses; with wrong run_id denied; with valid approval SUCCEEDS
            create_args = {
                "name": "Sarah Jenkins",
                "email": "s.jenkins@crestviewlogistics.com",
                "company": "Crestview Logistics",
                "priority": "High",
                "lead_score": 90,
            }
            tc_w = ToolCall(id="tc_w1", name="create_crm_contact", arguments=create_args)
            pending_res, approval_req = await gw.execute_tool_async(
                tc_w, session_id="s1", user_id="u1", run_id="run_ok"
            )
            assert pending_res.status == "pending_approval" and approval_req is not None

            approval_token = gw.approve_request(approval_req.request_id, session_id="s1", user_id="u1")

            # Wrong run_id MUST be rejected by MCP Server
            wrong_run_res, _ = await gw.execute_tool_async(
                tc_w, session_id="s1", user_id="u1", run_id="run_WRONG", approval_token=approval_token
            )
            assert wrong_run_res.status == "denied"

            # Valid run_id SUCCEEDS and writes to SQLite
            ok_write_res, _ = await gw.execute_tool_async(
                tc_w, session_id="s1", user_id="u1", run_id="run_ok", approval_token=approval_token
            )
            assert ok_write_res.status == "success"
            assert ok_write_res.output["status"] == "created"
            return approval_token, create_args

    used_approval_token, create_args = asyncio.run(_run())

    # 10. REPLAY PROTECTION ACROSS RECONNECT / SERVER RESTART:
    # Spawn a brand-new MCPClient + crm_mcp_server subprocess with same secrets & same SQLite DB
    async def _run_replay_after_reconnect():
        async with ProjectMCPClient(
            db_path=str(db_file),
            gateway_secret_hex=gw.gateway_secret_hex,
            approval_secret_hex=gw.approval_secret_hex,
        ) as client2:
            # First use a fresh READ proof, then replay the exact same proof
            proof_once = gw._mint_call_proof("search_crm_contact", {"email": "s.jenkins@crestviewlogistics.com"}, "s1", "u1", "r2")
            found = await client2.call_tool(
                "search_crm_contact",
                {"email": "s.jenkins@crestviewlogistics.com"},
                proof=proof_once,
                session_id="s1",
                user_id="u1",
                run_id="r2",
            )
            assert found["found"] is True

            # Replaying the exact same GatewayCallProof (nonce) MUST fail
            with pytest.raises(PermissionDeniedError, match="replay detected"):
                await client2.call_tool(
                    "search_crm_contact",
                    {"email": "s.jenkins@crestviewlogistics.com"},
                    proof=proof_once,
                    session_id="s1",
                    user_id="u1",
                    run_id="r2",
                )

            # Replaying the GatewayApprovalToken (jti) from the previous connection MUST fail
            fresh_proof = gw._mint_call_proof("create_crm_contact", create_args, "s1", "u1", "run_ok")
            with pytest.raises(PermissionDeniedError, match="replay detected"):
                await client2.call_tool(
                    "create_crm_contact",
                    create_args,
                    proof=fresh_proof,
                    approval_token=used_approval_token,
                    session_id="s1",
                    user_id="u1",
                    run_id="run_ok",
                )

    asyncio.run(_run_replay_after_reconnect())


def test_agent_loop_with_real_mcp_and_sqlite_memory_survives_restart(tmp_path):
    db_file = tmp_path / "agent_mcp_restart.db"
    inquiry = (
        "Hi, I'm Sarah Jenkins, VP of Ops at Crestview Logistics. "
        "We need AI CRM automation for HubSpot. Budget is $40,000 and launch in 4 weeks. "
        "Email: s.jenkins@crestviewlogistics.com."
    )

    # --- Phase A: Run Agent Loop with Real MCP + SQLite Memory, Approve WRITEs, Persist ---
    async def _session_1():
        db1 = SQLiteDatabase(db_file)
        mem1 = SQLiteMemoryStore(db1)
        reg1 = build_default_phase1_registry()
        gw1 = ToolExecutionGateway(reg1, policy=PermissionPolicy.ASK_ON_WRITE)
        router1 = LLMRouter(use_mock=True, is_production=False)

        async with ProjectMCPClient(
            db_path=str(db_file),
            gateway_secret_hex=gw1.gateway_secret_hex,
            approval_secret_hex=gw1.approval_secret_hex,
        ) as mcp1:
            gw1.attach_mcp_client(mcp1)
            orch1 = AgentOrchestrator(llm_router=router1, tool_registry=reg1, tool_gateway=gw1, memory_store=mem1)

            # Turn 1-2: READ succeeds via MCP, pauses on WRITE tools
            res_pending = await orch1.run(
                message=inquiry, session_id="sess_1", user_id="user_1", run_id="run_mcp_1"
            )
            assert res_pending.status == "pending_approval"
            assert res_pending.termination_reason == TerminationReason.PENDING_APPROVAL
            assert len(res_pending.pending_approvals) >= 1

            approved_tokens = {
                req.tool_name: gw1.approve_request(req.request_id, session_id="sess_1", user_id="user_1")
                for req in res_pending.pending_approvals
            }

            # Re-run with approved tokens: WRITE tools execute via MCP into SQLite, draft saved (sent=False)
            res_done = await orch1.run(
                message=inquiry,
                session_id="sess_1",
                user_id="user_1",
                run_id="run_mcp_1",
                pre_approved_tokens=approved_tokens,
            )
            assert res_done.status == "completed"
            assert res_done.termination_reason == TerminationReason.FINAL_ANSWER

    asyncio.run(_session_1())

    # --- Phase B (AFTER COMPLETE RESTART): Brand-new DB, Gateway, MCP Server & Client ---
    async def _session_2_after_restart():
        reg2 = build_default_phase1_registry()
        gw2 = ToolExecutionGateway(reg2, policy=PermissionPolicy.ASK_ON_WRITE)

        async with ProjectMCPClient(
            db_path=str(db_file),
            gateway_secret_hex=gw2.gateway_secret_hex,
            approval_secret_hex=gw2.approval_secret_hex,
        ) as mcp2:
            gw2.attach_mcp_client(mcp2)

            # 1. Memory persisted across restart and is searchable via MCP
            mem_res, _ = await gw2.execute_tool_async(
                ToolCall(id="tc_mem", name="search_memory_leads", arguments={"query": "crestviewlogistics"}),
                session_id="sess_2",
                user_id="user_2",
                run_id="run_after_restart",
            )
            assert mem_res.status == "success"
            assert mem_res.output["count"] >= 2
            assert mem_res.output["contexts"][0]["email"] == "s.jenkins@crestviewlogistics.com"

            # 2. CRM contact & saved draft (sent=False) persisted across restart
            crm_res, _ = await gw2.execute_tool_async(
                ToolCall(id="tc_crm", name="search_crm_contact", arguments={"email": "s.jenkins@crestviewlogistics.com"}),
                session_id="sess_2",
                user_id="user_2",
                run_id="run_after_restart",
            )
            assert crm_res.status == "success"
            assert crm_res.output["found"] is True
            cid = crm_res.output["contacts"][0]["contact_id"]

            hist_res, _ = await gw2.execute_tool_async(
                ToolCall(id="tc_hist", name="get_crm_lead_history", arguments={"contact_id": cid}),
                session_id="sess_2",
                user_id="user_2",
                run_id="run_after_restart",
            )
            assert hist_res.status == "success"
            assert hist_res.output["found"] is True
            assert len(hist_res.output["drafts"]) >= 1
            assert hist_res.output["drafts"][0]["sent"] == 0

    asyncio.run(_session_2_after_restart())
