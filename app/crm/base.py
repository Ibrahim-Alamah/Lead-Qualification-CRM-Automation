"""
Abstract BaseCRMAdapter interface.
Allows swapping SQLiteMockCRMAdapter with HubSpot / Salesforce later without
rewriting the Agent Loop, MCP Server, or business logic.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class BaseCRMAdapter(ABC):
    """Uniform CRM contract for contact, deal, note, history, and draft operations."""

    @abstractmethod
    def search_contact(self, email: Optional[str] = None, company: Optional[str] = None) -> Dict[str, Any]:
        """Search CRM contacts by email or company."""

    @abstractmethod
    def get_lead_history(self, contact_id: str) -> Dict[str, Any]:
        """Retrieve contact profile, associated deals, notes, and drafts."""

    @abstractmethod
    def create_contact(
        self,
        name: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        company: Optional[str] = None,
        role_or_title: Optional[str] = None,
        priority: str = "Medium",
        lead_score: int = 0,
        deal_name: Optional[str] = None,
        deal_amount: float = 0.0,
    ) -> Dict[str, Any]:
        """Create a new CRM contact (and optional deal)."""

    @abstractmethod
    def update_contact(
        self,
        contact_id: str,
        name: Optional[str] = None,
        phone: Optional[str] = None,
        company: Optional[str] = None,
        role_or_title: Optional[str] = None,
        priority: Optional[str] = None,
        lead_score: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update an existing CRM contact."""

    @abstractmethod
    def add_note(self, contact_id: str, note: str, run_id: Optional[str] = None) -> Dict[str, Any]:
        """Append a qualification note to a CRM contact."""

    @abstractmethod
    def save_reply_draft(
        self,
        draft_body: str,
        recipient_email: Optional[str] = None,
        subject: str = "Follow-up on your inquiry",
        contact_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save a draft reply for human review (NEVER sends real messages/emails)."""
