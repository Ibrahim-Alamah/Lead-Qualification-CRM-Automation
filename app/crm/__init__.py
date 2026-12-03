"""
CRM Adapter package.
Provides BaseCRMAdapter abstraction and SQLiteMockCRMAdapter implementation
so HubSpot / Salesforce can later replace the simulator without modifying the Agent.
"""

from app.crm.base import BaseCRMAdapter
from app.crm.sqlite_mock_adapter import SQLiteMockCRMAdapter

__all__ = ["BaseCRMAdapter", "SQLiteMockCRMAdapter"]
