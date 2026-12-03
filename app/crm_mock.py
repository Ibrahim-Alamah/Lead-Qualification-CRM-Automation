"""
Legacy CRM Simulator wrapper hardened against SSRF and deprecated datetime.utcnow().
Note: Capstone Agent operations execute through MCP -> SQLiteMockCRMAdapter.
"""

import ipaddress
import socket
import uuid
import logging
from datetime import datetime, timezone
from urllib.parse import urlparse
import httpx
from app.schemas import CRMSyncRequest, CRMSyncResponse

logger = logging.getLogger("LeadQualification.CRM")

ALLOWED_WEBHOOK_SCHEMES = {"https"}


def _is_safe_webhook_url(url: str) -> bool:
    """Reject non-HTTPS URLs and private/loopback/link-local IP targets to prevent SSRF."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ALLOWED_WEBHOOK_SCHEMES or not parsed.hostname:
            return False
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


class CRMSimulator:
    """Simulates CRM Contact and Deal generation with SSRF-protected optional webhook forwarding."""

    @staticmethod
    async def sync_lead(request: CRMSyncRequest) -> CRMSyncResponse:
        lead = request.lead_result
        destination = request.crm_destination or "HubSpot"
        timestamp = datetime.now(timezone.utc).isoformat()

        contact_id = f"crm_cnt_{uuid.uuid4().hex[:8]}"
        deal_id = f"crm_deal_{uuid.uuid4().hex[:8]}" if lead.priority.value != "Low" else None

        webhook_code = None
        webhook_note = ""

        target_webhook = request.webhook_url
        if target_webhook:
            if not _is_safe_webhook_url(target_webhook):
                raise ValueError("Unsafe webhook_url rejected (only public HTTPS endpoints are permitted).")
            try:
                payload = {
                    "event": "lead.qualified",
                    "timestamp": timestamp,
                    "crm_destination": destination,
                    "simulated_contact_id": contact_id,
                    "simulated_deal_id": deal_id,
                    "qualification": lead.model_dump(),
                }
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(target_webhook, json=payload)
                    webhook_code = resp.status_code
                    webhook_note = f" (Webhook dispatched - HTTP {webhook_code})"
            except Exception as e:
                logger.warning("Failed to forward payload to webhook: %s", type(e).__name__)
                webhook_note = f" (Webhook dispatch failed: {type(e).__name__})"

        message = (
            f"Successfully synced lead to {destination}. "
            f"Contact ID: {contact_id}"
            f"{f', Deal ID: {deal_id}' if deal_id else ''}."
            f"{webhook_note}"
        )

        return CRMSyncResponse(
            status="success",
            synced_at=timestamp,
            target_crm=destination,
            crm_contact_id=contact_id,
            crm_deal_id=deal_id,
            webhook_status_code=webhook_code,
            message=message,
        )
