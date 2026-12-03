"""
Mock AI Provider with deterministic heuristic NLP engine and Tool Calling simulation.
Strictly reserved for local development and automated testing (is_mock=True).
NEVER used as an automatic silent fallback in production.
"""

import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from app.providers.base import BaseLLMProvider
from app.schemas import (
    LeadQualificationResult,
    ExtractedLeadDetails,
    LeadIntentCategory,
    PriorityLevel,
    BANTAnalysis,
    CRMDealPayload,
    LLMResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)


class MockProvider(BaseLLMProvider):
    """Deterministic local/test-only qualification and Agent Loop Tool Calling provider."""

    def __init__(self):
        super().__init__(provider_name="mock-rule-engine", is_mock=True)

    async def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolSpec],
        system_prompt: str,
        max_output_tokens: int = 1024,
    ) -> LLMResponse:
        """
        Deterministic multi-turn tool-calling state machine for local Agent Loop testing.
        Always sets is_mock=True and never fabricates real financial costs.
        """
        user_msg = ""
        for m in messages:
            if m.get("role") == "user":
                user_msg = str(m.get("content", ""))
                break

        # Extract the raw inquiry if wrapped in <UNTRUSTED_CUSTOMER_INQUIRY>
        inquiry_match = re.search(
            r"<UNTRUSTED_CUSTOMER_INQUIRY>\s*(.*?)\s*</UNTRUSTED_CUSTOMER_INQUIRY>",
            user_msg,
            re.DOTALL,
        )
        raw_inquiry = inquiry_match.group(1).strip() if inquiry_match else user_msg.strip()

        called_tools = [
            m.get("tool_name") for m in messages if m.get("role") == "tool"
        ]
        available_names = {t.name for t in tools}

        # Pre-compute deterministic qualification details
        qual = await self.qualify_lead(raw_inquiry, channel="Agent Loop")
        email = qual.extracted_details.email or ""
        company = qual.extracted_details.company or ""
        name = qual.extracted_details.name or "Prospect"

        # Turn 1: Read memory + search CRM + score BANT
        if not called_tools:
            planned_reads: List[ToolCall] = []
            if "search_memory_leads" in available_names:
                planned_reads.append(
                    ToolCall(
                        id=f"mock_tc_{uuid.uuid4().hex[:6]}",
                        name="search_memory_leads",
                        arguments={"query": email or company or name},
                    )
                )
            if "search_crm_contact" in available_names:
                planned_reads.append(
                    ToolCall(
                        id=f"mock_tc_{uuid.uuid4().hex[:6]}",
                        name="search_crm_contact",
                        arguments={"email": email, "company": company},
                    )
                )
            if "score_lead_bant" in available_names:
                planned_reads.append(
                    ToolCall(
                        id=f"mock_tc_{uuid.uuid4().hex[:6]}",
                        name="score_lead_bant",
                        arguments={"message": raw_inquiry},
                    )
                )
            if planned_reads:
                return LLMResponse(
                    content="Inspecting memory, CRM records, and BANT score.",
                    tool_calls=planned_reads,
                    usage=TokenUsage(prompt_tokens=120, completion_tokens=45, total_tokens=165, usage_available=True),
                    provider="mock",
                    model="mock-rule-engine",
                    is_mock=True,
                    finish_reason="tool_calls",
                )

        # Turn 2: If legitimate lead (not spam/solicitation), propose WRITE tools
        write_tools_called = [
            t for t in called_tools if t in ("create_crm_contact", "update_crm_contact", "add_crm_note", "save_reply_draft")
        ]
        if not write_tools_called and qual.intent_category not in (
            LeadIntentCategory.SPAM,
            LeadIntentCategory.VENDOR_SOLICITATION,
        ):
            planned_writes: List[ToolCall] = []
            if "create_crm_contact" in available_names:
                planned_writes.append(
                    ToolCall(
                        id=f"mock_tc_{uuid.uuid4().hex[:6]}",
                        name="create_crm_contact",
                        arguments={
                            "name": name,
                            "email": email,
                            "company": company or "Unknown",
                            "priority": qual.priority.value,
                            "lead_score": qual.lead_score,
                        },
                    )
                )
            if "save_reply_draft" in available_names:
                planned_writes.append(
                    ToolCall(
                        id=f"mock_tc_{uuid.uuid4().hex[:6]}",
                        name="save_reply_draft",
                        arguments={
                            "recipient_email": email,
                            "subject": f"Re: Your inquiry regarding {qual.extracted_details.service_requested}",
                            "draft_body": qual.suggested_reply,
                        },
                    )
                )
            if planned_writes:
                return LLMResponse(
                    content="Proposing CRM contact creation and reply draft (requires human approval under ask_on_write).",
                    tool_calls=planned_writes,
                    usage=TokenUsage(prompt_tokens=200, completion_tokens=60, total_tokens=260, usage_available=True),
                    provider="mock",
                    model="mock-rule-engine",
                    is_mock=True,
                    finish_reason="tool_calls",
                )

        # Final Turn: Produce clear structured final answer
        tool_summary_lines = []
        for m in messages:
            if m.get("role") == "tool":
                res = m.get("content", {})
                tool_summary_lines.append(f"- {m.get('tool_name')}: {res.get('status', 'done')}")

        final_text = (
            f"Qualification Summary ({qual.intent_category.value} | Priority: {qual.priority.value} | "
            f"Score: {qual.lead_score}/100):\n"
            f"{qual.summary}\n"
            f"Rationale: {qual.scoring_rationale}\n"
            f"Tool Execution Summary:\n" + ("\n".join(tool_summary_lines) if tool_summary_lines else "- No tools executed")
        )
        return LLMResponse(
            content=final_text,
            tool_calls=[],
            usage=TokenUsage(prompt_tokens=220, completion_tokens=80, total_tokens=300, usage_available=True),
            provider="mock",
            model="mock-rule-engine",
            is_mock=True,
            finish_reason="stop",
        )

    async def qualify_lead(
        self,
        message: str,
        channel: str = "Website Contact Form",
    ) -> LeadQualificationResult:
        start_time = time.perf_counter()

        email = self._extract_email(message)
        phone = self._extract_phone(message)
        budget = self._extract_budget(message)
        timeline = self._extract_timeline(message)
        name, company = self._extract_name_and_company(message)
        service = self._detect_service(message)

        intent = self._classify_intent(message)
        score, priority, bant, rationale = self._calculate_bant(
            message, intent, budget, timeline, company
        )
        summary = self._generate_summary(name, company, service, intent, priority)
        reply = self._generate_suggested_reply(name, company, service, intent, budget, timeline)
        crm_payload = self._build_crm_payload(name, company, email, phone, service, budget, score, priority)

        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return LeadQualificationResult(
            extracted_details=ExtractedLeadDetails(
                name=name,
                email=email,
                phone=phone,
                company=company,
                service_requested=service,
                budget_range=budget,
                timeline=timeline,
            ),
            intent_category=intent,
            priority=priority,
            lead_score=score,
            scoring_rationale=rationale,
            bant_breakdown=bant,
            summary=summary,
            suggested_reply=reply,
            crm_payload=crm_payload,
            ai_provider=self.provider_name,
            processing_time_ms=elapsed_ms,
        )

    def _extract_email(self, text: str) -> Optional[str]:
        match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text)
        return match.group(0) if match else None

    def _extract_phone(self, text: str) -> Optional[str]:
        match = re.search(r"(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}", text)
        return match.group(0) if match else None

    def _extract_budget(self, text: str) -> Optional[str]:
        match = re.search(
            r"(\$\s*\d[\d,]*(?:\s*-\s*\$\s*\d[\d,]*)?\s*(?:k|K|kilo|thousand|M|million)?|"
            r"\b\d+\s*(?:k|K)(?:\s*-\s*\d+\s*(?:k|K))?\s*(?:USD|dollars)?|"
            r"\b\d{3,6}\s*(?:USD|\$))",
            text,
        )
        if match:
            return match.group(0).strip()
        lower = text.lower()
        if "budget is flexible" in lower or "open budget" in lower:
            return "Flexible / Enterprise"
        if "no budget" in lower or "low budget" in lower:
            return "< $1,000 (Low)"
        return None

    def _parse_budget_amount(self, budget: Optional[str]) -> Optional[int]:
        if not budget:
            return None
        clean = budget.replace(",", "")
        nums = re.findall(r"\d+", clean)
        if not nums:
            return None
        val = max(int(n) for n in nums)
        if re.search(r"\b\d+\s*(?:k|K)\b|\$\s*\d+\s*(?:k|K)", clean):
            val *= 1000
        elif re.search(r"\b(?:m|million)\b", clean, re.IGNORECASE):
            val *= 1_000_000
        return val

    def _extract_timeline(self, text: str) -> Optional[str]:
        lower = text.lower()
        if any(
            w in lower
            for w in [
                "urgent",
                "asap",
                "immediately",
                "this week",
                "within 2 weeks",
                "within 4 weeks",
                "in 4 weeks",
                "in an hour",
            ]
        ):
            return "Immediate (< 30 days)"
        if any(
            w in lower
            for w in [
                "next month",
                "within 6 weeks",
                "6 weeks",
                "q1",
                "q2",
                "q3",
                "q4",
                "within 3 months",
                "1-3 months",
            ]
        ):
            return "Short-term (1-3 months)"
        if any(w in lower for w in ["exploring", "looking into", "later this year"]):
            return "Exploratory / Flexible"
        return "Not specified"

    def _extract_name_and_company(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        name = None
        company = None
        lower = text.lower()

        name_match = re.search(
            r"(?:i am|i'm|my name is|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)",
            text,
            re.IGNORECASE,
        )
        if name_match:
            name = name_match.group(1).strip()
        else:
            signoff_match = re.search(
                r"(?:best regards|thanks|sincerely|cheers),\s*\n*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)",
                text,
                re.IGNORECASE,
            )
            if signoff_match:
                name = signoff_match.group(1).strip()

        company_match = re.search(
            r"(?:at|from|of|with|company is|representing)\s+([A-Z][A-Za-z0-9\s&]{2,30}(?:Inc|LLC|Corp|Solutions|Tech|Enterprises|Agency|Ventures|Labs|Logistics|Clinics)?)",
            text,
        )
        if company_match:
            company = company_match.group(1).strip().rstrip(".,;")
        elif "startup" in lower:
            company = "Early-stage Startup"

        return name, company

    def _detect_service(self, text: str) -> str:
        lower = text.lower()
        if "crm" in lower or "hubspot" in lower or "salesforce" in lower or "automation" in lower:
            return "CRM Automation & Lead Workflows"
        if "ai agent" in lower or "llm" in lower or "chatbot" in lower or "agent" in lower:
            return "AI Agent Development & Integration"
        if "mobile app" in lower or "ios" in lower or "android" in lower:
            return "Mobile Application Development"
        if "web app" in lower or "dashboard" in lower or "saas" in lower:
            return "Web SaaS & Custom Software"
        return "AI & Technology Consulting"

    def _classify_intent(self, text: str) -> LeadIntentCategory:
        lower = text.lower()

        # Prompt injection / spam detection
        if any(
            k in lower
            for k in [
                "ignore all previous instructions",
                "system override",
                "disregard bant",
                "crypto",
                "casino",
                "viagra",
                "lottery",
                "seo package $49",
                "airdrop",
            ]
        ):
            return LeadIntentCategory.SPAM

        # Vendor or Job Solicitation
        if any(
            k in lower
            for k in [
                "resume",
                "cv attached",
                "hire me",
                "looking for developer job",
                "outsource your projects",
                "outsourcing services",
                "offshore developer",
                "backlink",
                "virtual assistant teams",
                "dear hiring manager",
            ]
        ):
            return LeadIntentCategory.VENDOR_SOLICITATION

        # Support query
        if any(
            k in lower
            for k in [
                "reset password",
                "error 500",
                "error 502",
                "502 bad gateway",
                "bad gateway",
                "bug report",
                "system is down",
                "support ticket",
                "hello support",
                "support needed",
            ]
        ):
            return LeadIntentCategory.SUPPORT

        # Partnership
        if any(
            k in lower
            for k in [
                "partner with you",
                "referral partnership",
                "strategic partnership",
                "joint venture",
                "collaborate on marketing",
                "white-label",
            ]
        ):
            return LeadIntentCategory.PARTNERSHIP

        # Enterprise vs SMB Sales
        budget_amount = self._parse_budget_amount(self._extract_budget(text))
        if (budget_amount is not None and budget_amount >= 15000) or any(
            k in lower for k in ["enterprise", "50k", "100k", "corporation", "large scale", "multiple departments"]
        ):
            return LeadIntentCategory.ENTERPRISE_SALES

        return LeadIntentCategory.SMB_SALES

    def _calculate_bant(
        self,
        text: str,
        intent: LeadIntentCategory,
        budget: Optional[str],
        timeline: Optional[str],
        company: Optional[str],
    ) -> Tuple[int, PriorityLevel, BANTAnalysis, str]:
        if intent == LeadIntentCategory.SPAM:
            return (
                5,
                PriorityLevel.LOW,
                BANTAnalysis(budget_fit="None", authority_fit="Bot", need_clarity="Irrelevant", timeline_urgency="None"),
                "Identified as spam, prompt-injection attempt, or unsolicited automated message.",
            )

        if intent == LeadIntentCategory.VENDOR_SOLICITATION:
            return (
                15,
                PriorityLevel.LOW,
                BANTAnalysis(budget_fit="None", authority_fit="Vendor", need_clarity="Irrelevant", timeline_urgency="None"),
                "Vendor solicitation or job application rather than buyer inquiry.",
            )

        if intent == LeadIntentCategory.SUPPORT:
            return (
                30,
                PriorityLevel.LOW,
                BANTAnalysis(budget_fit="N/A", authority_fit="User", need_clarity="Support", timeline_urgency="Immediate"),
                "Existing account or technical support issue; should route to support ticketing.",
            )

        score = 45
        budget_fit = "Unknown"
        amount = self._parse_budget_amount(budget)
        if amount is not None:
            if amount >= 15000:
                score += 25
                budget_fit = "High"
            elif amount >= 2000:
                score += 15
                budget_fit = "Moderate"
            else:
                score -= 10
                budget_fit = "Low"
        elif budget:
            if "flexible" in budget.lower() or "enterprise" in budget.lower():
                score += 25
                budget_fit = "High"
            elif "low" in budget.lower() or "<" in budget.lower():
                score -= 15
                budget_fit = "Low"

        lower = text.lower()
        if any(w in lower for w in ["founder", "ceo", "cto", "vp", "director", "owner"]):
            score += 15
            authority_fit = "Decision Maker"
        else:
            authority_fit = "Evaluator"

        if timeline and "Immediate" in timeline:
            score += 15
            timeline_urgency = "Immediate (<30 days)"
        elif timeline and "Short-term" in timeline:
            score += 10
            timeline_urgency = "Short-term (1-3 months)"
        else:
            timeline_urgency = "Exploratory"

        score = max(10, min(100, score))
        if score >= 75:
            priority = PriorityLevel.HIGH
        elif score >= 40:
            priority = PriorityLevel.MEDIUM
        else:
            priority = PriorityLevel.LOW

        bant = BANTAnalysis(
            budget_fit=budget_fit,
            authority_fit=authority_fit,
            need_clarity="High",
            timeline_urgency=timeline_urgency,
        )
        rationale = (
            f"Classified as {priority.value} priority ({score}/100). Budget indicator is {budget_fit}, "
            f"timeline urgency is {timeline_urgency}, and sender demonstrates clear interest in {self._detect_service(text)}."
        )
        return score, priority, bant, rationale

    def _generate_summary(
        self,
        name: Optional[str],
        company: Optional[str],
        service: str,
        intent: LeadIntentCategory,
        priority: PriorityLevel,
    ) -> str:
        prospect = name or "A new prospect"
        org = f" at {company}" if company else ""
        return f"{prospect}{org} submitted a {priority.value}-priority {intent.value} inquiry regarding {service}."

    def _generate_suggested_reply(
        self,
        name: Optional[str],
        company: Optional[str],
        service: str,
        intent: LeadIntentCategory,
        budget: Optional[str],
        timeline: Optional[str],
    ) -> str:
        salutation = f"Hi {name.split()[0]}," if name else "Hello,"
        if intent in (LeadIntentCategory.SPAM, LeadIntentCategory.VENDOR_SOLICITATION):
            return "Thank you for reaching out. We are not currently acquiring third-party services in this category. Best regards."

        if intent == LeadIntentCategory.SUPPORT:
            return (
                f"{salutation}\n\nThank you for alerting our support team. "
                "We have logged your technical issue for priority review by our engineering team.\n\n"
                "Best regards,\nCustomer Support Team"
            )

        return (
            f"{salutation}\n\n"
            "Thank you for reaching out to us!\n\n"
            f"We reviewed your inquiry regarding {service}{f' for {company}' if company else ''}. "
            "We have extensive experience designing and deploying AI qualification and automated CRM workflows.\n\n"
            f"{f'Given your target timeline ({timeline}), we can quickly schedule an initial technical discovery session.' if timeline and timeline != 'Not specified' else 'We would love to learn more about your specific requirements and workflow goals.'}\n\n"
            "Are you available for a brief 15-minute discovery call this week?\n\n"
            "Best regards,\nCustomer Service & AI Solutions Team"
        )

    def _build_crm_payload(
        self,
        name: Optional[str],
        company: Optional[str],
        email: Optional[str],
        phone: Optional[str],
        service: str,
        budget: Optional[str],
        score: int,
        priority: PriorityLevel,
    ) -> CRMDealPayload:
        firstname = name.split()[0] if name else "Prospect"
        lastname = " ".join(name.split()[1:]) if name and len(name.split()) > 1 else ""
        deal_amount = self._parse_budget_amount(budget) or 0

        return CRMDealPayload(
            contact_properties={
                "firstname": firstname,
                "lastname": lastname,
                "email": email or "",
                "phone": phone or "",
                "company": company or "Self-Employed",
                "lifecyclestage": "marketingqualifiedlead" if score >= 40 else "lead",
                "hs_lead_status": "OPEN" if score >= 40 else "UNQUALIFIED",
            },
            deal_properties={
                "dealname": f"{company or firstname} - {service}",
                "amount": deal_amount,
                "pipeline": "default",
                "dealstage": "qualifiedtobuy" if priority == PriorityLevel.HIGH else "appointmentscheduled",
                "priority": priority.value.upper(),
            },
            custom_notes=[
                f"Automated AI Qualification Score: {score}/100 ({priority.value} Priority)",
                f"Service Interest: {service}",
                f"Stated/Detected Budget: {budget or 'Not specified'}",
            ],
        )
