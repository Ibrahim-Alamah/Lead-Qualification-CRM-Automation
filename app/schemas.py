"""
Pydantic schemas for Lead Qualification & CRM Automation Agent.
Defines input models, BANT qualification outputs, CRM payloads, and Agent Loop/Tooling contracts.
"""

from enum import Enum
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field


class PriorityLevel(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class LeadIntentCategory(str, Enum):
    ENTERPRISE_SALES = "Enterprise Sales"
    SMB_SALES = "SMB Sales"
    PARTNERSHIP = "Partnership"
    SUPPORT = "Technical Support"
    VENDOR_SOLICITATION = "Vendor / Job Solicitation"
    SPAM = "Spam / Irrelevant"


class ToolAccessType(str, Enum):
    READ = "READ"
    WRITE = "WRITE"


class PermissionPolicy(str, Enum):
    AUTO = "auto"
    ASK_ON_WRITE = "ask_on_write"
    ALWAYS_ASK = "always_ask"


class TerminationReason(str, Enum):
    FINAL_ANSWER = "final_answer"
    MAX_TURNS = "max_turns"
    USAGE_LIMIT = "usage_limit"
    BUDGET_LIMIT = "budget_limit"
    PENDING_APPROVAL = "pending_approval"
    PROVIDER_ERROR = "provider_error"
    EXPLICIT_FAILURE = "explicit_failure"
    SECURITY_BLOCKED = "security_blocked"


class BANTAnalysis(BaseModel):
    """BANT (Budget, Authority, Need, Timeline) Qualification Breakdown."""
    budget_fit: str = Field(
        default="Unknown",
        description="Assessment of budget suitability: High, Moderate, Low, or Unknown"
    )
    authority_fit: str = Field(
        default="Unknown",
        description="Apparent authority level of the sender: Decision Maker, Influencer, Evaluator, or Unknown"
    )
    need_clarity: str = Field(
        default="Moderate",
        description="Clarity and alignment of the prospect's need: Critical, High, Moderate, Vague, or Irrelevant"
    )
    timeline_urgency: str = Field(
        default="Exploratory",
        description="Urgency of project execution: Immediate (<30 days), Short-term (1-3 months), Exploratory, or None"
    )


class ExtractedLeadDetails(BaseModel):
    """Key contact and operational information extracted from raw lead text."""
    name: Optional[str] = Field(default=None, description="Full name or first name of the prospect")
    email: Optional[str] = Field(default=None, description="Prospect email address if detected")
    phone: Optional[str] = Field(default=None, description="Prospect phone number if detected")
    company: Optional[str] = Field(default=None, description="Prospect company or organization name")
    role_or_title: Optional[str] = Field(default=None, description="Prospect job title or role")
    service_requested: Optional[str] = Field(default=None, description="Specific service, product, or solution requested")
    budget_range: Optional[str] = Field(default=None, description="Explicit budget or estimated spending capacity")
    timeline: Optional[str] = Field(default=None, description="Target timeline or deadline for completion")


class CRMDealPayload(BaseModel):
    """Structured CRM-ready payload formatted for HubSpot / Salesforce ingestion."""
    contact_properties: Dict[str, Any] = Field(
        default_factory=dict,
        description="Key-value pairs matching standard CRM Contact fields"
    )
    deal_properties: Dict[str, Any] = Field(
        default_factory=dict,
        description="Key-value pairs matching standard CRM Deal/Opportunity fields"
    )
    custom_notes: List[str] = Field(
        default_factory=list,
        description="CRM activity notes summarizing qualification, BANT insights, and next steps"
    )


class LeadQualificationResult(BaseModel):
    """Complete structured qualification result."""
    extracted_details: ExtractedLeadDetails = Field(
        description="Structured key contact & project details extracted from the message"
    )
    intent_category: LeadIntentCategory = Field(
        description="Classified business intent category of the inquiry"
    )
    priority: PriorityLevel = Field(
        description="Action priority tier: High (hot opportunity), Medium (warm), Low (cold/unqualified)"
    )
    lead_score: int = Field(
        ge=0,
        le=100,
        description="Numerical qualification score from 0 to 100"
    )
    scoring_rationale: str = Field(
        description="Concise rationale explaining the lead score based on BANT indicators"
    )
    bant_breakdown: BANTAnalysis = Field(
        description="BANT qualification dimensions"
    )
    summary: str = Field(
        description="Executive 1-2 sentence overview for the team"
    )
    suggested_reply: str = Field(
        description="Tailored, professional draft email/message addressing the prospect's needs"
    )
    crm_payload: CRMDealPayload = Field(
        description="Normalized structured payload formatted for CRM ingestion"
    )
    ai_provider: Optional[str] = Field(
        default="gemini",
        description="AI provider that processed the lead (e.g. gemini, openai, mock)"
    )
    processing_time_ms: Optional[float] = Field(
        default=None,
        description="Time taken in milliseconds to qualify the lead"
    )


class LeadInquiryRequest(BaseModel):
    """Input payload sent to the qualification engine or agent."""
    message: str = Field(
        ...,
        min_length=5,
        max_length=5000,
        description="Raw incoming inquiry text from email, contact form, or chat"
    )
    channel: Optional[str] = Field(
        default="Website Contact Form",
        description="Acquisition channel (e.g. Website Contact Form, Email, LinkedIn, Chatbot)"
    )
    sender_metadata: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="Optional metadata like sender IP, referrer URL, or country"
    )


class CRMSyncRequest(BaseModel):
    """Request to trigger CRM sync simulator."""
    lead_result: LeadQualificationResult
    crm_destination: Optional[str] = Field(
        default="HubSpot",
        description="Target CRM (e.g. HubSpot, Salesforce, Pipedrive, n8n Webhook)"
    )
    webhook_url: Optional[str] = Field(
        default=None,
        description="Optional custom webhook URL to forward the payload to"
    )


class CRMSyncResponse(BaseModel):
    """Response returned by the CRM sync simulator."""
    status: str = Field(default="success")
    synced_at: str
    target_crm: str
    crm_contact_id: str
    crm_deal_id: Optional[str] = None
    webhook_status_code: Optional[int] = None
    message: str


# ==============================================================================
# Phase 1 Agent Foundation Schemas
# ==============================================================================

class ToolSpec(BaseModel):
    """Declarative specification for an allowed agent tool."""
    name: str
    description: str
    access_type: ToolAccessType
    parameters_schema: Dict[str, Any] = Field(default_factory=dict)


class ToolCall(BaseModel):
    """A tool call emitted by an LLM provider."""
    id: str
    name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    thought_signature: Optional[str] = None


class ToolResult(BaseModel):
    """Result returned from ToolExecutionGateway after handling a ToolCall."""
    tool_call_id: str
    tool_name: str
    status: str  # "success" | "pending_approval" | "denied" | "error"
    output: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    approval_request_id: Optional[str] = None


class TokenUsage(BaseModel):
    """Actual token usage reported by an LLM provider (None when unavailable)."""
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    usage_available: bool = False


class LLMResponse(BaseModel):
    """Normalized response returned by BaseLLMProvider.chat_with_tools."""
    content: Optional[str] = None
    tool_calls: List[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider: str
    model: str
    is_mock: bool = False
    finish_reason: Optional[str] = None


class ApprovalRequest(BaseModel):
    """Pending human approval request created by ToolExecutionGateway for WRITE tools."""
    request_id: str
    run_id: str
    session_id: str
    user_id: str
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    args_hash: str
    status: str = "pending"  # "pending" | "approved" | "denied"
    created_at: float
    expires_at: float
    reason: Optional[str] = None


class AgentStepRecord(BaseModel):
    """Traceable record of a single turn in the Agent Loop."""
    turn: int
    provider: str
    model: str
    is_mock: bool
    llm_content: Optional[str] = None
    tool_calls: List[ToolCall] = Field(default_factory=list)
    tool_results: List[ToolResult] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)


class AgentRunResult(BaseModel):
    """Complete result returned by AgentOrchestrator for a task run."""
    run_id: str
    session_id: str
    user_id: str
    status: str  # "completed" | "pending_approval" | "failed" | "stopped"
    termination_reason: TerminationReason
    final_answer: Optional[str] = None
    error: Optional[str] = None
    turns_executed: int = 0
    llm_calls_made: int = 0
    total_tokens_used: int = 0
    provider_used: Optional[str] = None
    model_used: Optional[str] = None
    is_mock: bool = False
    steps: List[AgentStepRecord] = Field(default_factory=list)
    pending_approvals: List[ApprovalRequest] = Field(default_factory=list)
