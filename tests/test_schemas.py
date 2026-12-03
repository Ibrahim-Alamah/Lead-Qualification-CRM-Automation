"""
Unit tests for Pydantic data schemas.
"""

import pytest
from app.schemas import (
    LeadInquiryRequest,
    LeadQualificationResult,
    ExtractedLeadDetails,
    LeadIntentCategory,
    PriorityLevel,
    BANTAnalysis,
    CRMDealPayload
)


def test_lead_inquiry_request_validation():
    req = LeadInquiryRequest(
        message="Looking for an AI chatbot for our legal firm with $10k budget.",
        channel="Website Form"
    )
    assert req.message.startswith("Looking for")
    assert req.channel == "Website Form"


def test_lead_qualification_result_serialization():
    result = LeadQualificationResult(
        extracted_details=ExtractedLeadDetails(
            name="John Doe",
            company="Acme Corp",
            email="john@acme.com",
            service_requested="AI Automation",
            budget_range="$20,000"
        ),
        intent_category=LeadIntentCategory.ENTERPRISE_SALES,
        priority=PriorityLevel.HIGH,
        lead_score=85,
        scoring_rationale="Strong budget and enterprise scope.",
        bant_breakdown=BANTAnalysis(
            budget_fit="High",
            authority_fit="Decision Maker",
            need_clarity="High",
            timeline_urgency="Immediate"
        ),
        summary="John Doe at Acme Corp is looking for AI Automation.",
        suggested_reply="Hi John, thanks for reaching out...",
        crm_payload=CRMDealPayload(
            contact_properties={"firstname": "John", "lastname": "Doe"},
            deal_properties={"dealname": "Acme - AI Automation", "amount": 20000}
        )
    )

    dumped_json = result.model_dump_json()
    assert "John Doe" in dumped_json
    assert "ENTERPRISE_SALES" in dumped_json or "Enterprise Sales" in dumped_json

    # Test roundtrip
    restored = LeadQualificationResult.model_validate_json(dumped_json)
    assert restored.lead_score == 85
    assert restored.priority == PriorityLevel.HIGH
