"""
Phase 1 Agent Foundation package.
Provides Single Agent Orchestrator, ToolExecutionGateway (with GatewayCallProof &
GatewayApprovalToken), PreliminaryBudgetGuard, and the 8 approved ToolSpecs.
"""

from app.agent.budget_guard import PreliminaryBudgetGuard, UsageLimitExceededError
from app.agent.tool_gateway import (
    BoundaryVerifier,
    GatewayApprovalToken,
    GatewayCallProof,
    PermissionDeniedError,
    ToolExecutionGateway,
    canonical_json_hash,
)
from app.agent.tool_registry import ToolRegistry, build_default_phase1_registry
from app.agent.orchestrator import AgentOrchestrator

__all__ = [
    "AgentOrchestrator",
    "BoundaryVerifier",
    "GatewayApprovalToken",
    "GatewayCallProof",
    "PermissionDeniedError",
    "PreliminaryBudgetGuard",
    "ToolExecutionGateway",
    "ToolRegistry",
    "UsageLimitExceededError",
    "build_default_phase1_registry",
    "canonical_json_hash",
]
