"""
FastAPI Main Application for Lead Qualification & CRM Automation Prototype.
Provides REST API endpoints, Swagger documentation, and serves the interactive dashboard UI.
"""

import json
from pathlib import Path
from typing import List, Dict, Any
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from app.config import settings
from app.engine import engine
from app.crm_mock import CRMSimulator
from app.schemas import (
    LeadInquiryRequest,
    LeadQualificationResult,
    CRMSyncRequest,
    CRMSyncResponse
)

# Base Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"
DATA_DIR = PROJECT_ROOT / "data"

app = FastAPI(
    title="AI Lead Qualification & CRM Automation Prototype",
    description=(
        "Production-ready Proof-of-Concept for automated inbound lead qualification, "
        "BANT analysis, priority scoring, executive summaries, personalized response drafting, "
        "and structured CRM payload generation (HubSpot/Salesforce/n8n ready)."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Enable CORS for development flexibility
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files directory if it exists
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_dashboard():
    """Serves the interactive web playground dashboard."""
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse(
        content={
            "message": "AI Lead Qualification API is operational. Visit /docs for Swagger UI.",
            "status": "healthy"
        }
    )


@app.post(
    "/api/qualify",
    response_model=LeadQualificationResult,
    tags=["Lead Qualification"],
    summary="Qualify Inbound Lead Inquiry",
    description="Analyzes an incoming inquiry using BANT criteria and returns structured qualification data."
)
async def qualify_lead_endpoint(request: LeadInquiryRequest):
    try:
        result = await engine.qualify(request)
        return result
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to qualify lead inquiry: {str(e)}"
        )


@app.post(
    "/api/crm/sync",
    response_model=CRMSyncResponse,
    tags=["CRM Automation"],
    summary="Simulate CRM Sync & Webhook Forwarding",
    description="Simulates injecting qualified contact & deal properties into HubSpot/Salesforce or forwarding to a webhook."
)
async def sync_crm_endpoint(request: CRMSyncRequest):
    try:
        response = await CRMSimulator.sync_lead(request)
        return response
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"CRM sync simulation failed: {str(e)}"
        )


@app.get(
    "/api/samples",
    response_model=List[Dict[str, Any]],
    tags=["Dataset & Testing"],
    summary="Get Pre-loaded Realistic Inbound Lead Samples",
    description="Returns pre-configured sample lead inquiries (Enterprise, SMB, Support, Spam) for quick testing."
)
async def get_sample_leads():
    samples_file = DATA_DIR / "sample_leads.json"
    if not samples_file.exists():
        return []
    with open(samples_file, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get(
    "/api/health",
    tags=["System Diagnostics"],
    summary="System Health & Provider Diagnostics",
    description="Returns engine status, active provider, key counts, and rotation metrics."
)
async def get_system_health():
    return {
        "status": "operational",
        "engine": engine.get_status()
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)
