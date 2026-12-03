"""
Integration tests for FastAPI endpoints.
"""

import pytest
from starlette.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "operational"
    assert "engine" in data


def test_samples_endpoint():
    response = client.get("/api/samples")
    assert response.status_code == 200
    samples = response.json()
    assert isinstance(samples, list)
    assert len(samples) >= 4
    assert "message" in samples[0]


def test_qualify_lead_endpoint():
    payload = {
        "message": "Hi, I am Sarah from Crestview. We need an AI qualification system for our sales team with a $35k budget.",
        "channel": "Website Contact Form"
    }
    response = client.post("/api/qualify", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert "lead_score" in data
    assert 0 <= data["lead_score"] <= 100
    assert "priority" in data
    assert "suggested_reply" in data
    assert "crm_payload" in data
    assert data["priority"] in ["High", "Medium", "Low"]


def test_crm_sync_endpoint():
    qualify_res = client.post("/api/qualify", json={
        "message": "David Miller from Dental Care looking for AI booking, budget $4,000.",
        "channel": "Email"
    })
    lead_data = qualify_res.json()

    sync_payload = {
        "lead_result": lead_data,
        "crm_destination": "HubSpot"
    }
    sync_res = client.post("/api/crm/sync", json=sync_payload)
    assert sync_res.status_code == 200
    sync_json = sync_res.json()
    assert sync_json["status"] == "success"
    assert "crm_contact_id" in sync_json
    assert sync_json["target_crm"] == "HubSpot"
