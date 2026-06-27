"""FastAPI REST Layer + AgentCore Handler — Contract Review Agent"""
import time, uuid, json, logging
from datetime import datetime
from fastapi import FastAPI
from pydantic import BaseModel
from typing import Optional
from agents.orchestrator_agent import orchestrate_contract_review

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Contract Review Agent", version="1.0.0")

class ContractSubmission(BaseModel):
    document_uri: str              # S3 URI of the contract PDF/DOCX
    contract_type: str             # VENDOR|EMPLOYMENT|CUSTOMER|PARTNERSHIP|REGULATORY|IP|REAL_ESTATE
    counterparty_name: str
    estimated_value: float = 0.0
    submitted_by: str
    submitter_email: str
    business_owner_email: str
    urgency: str = "STANDARD"     # URGENT|STANDARD|ROUTINE
    document_format: str = "pdf"  # pdf|docx|text
    has_payment_data: bool = False
    counterparty_country: str = "US"
    notes: Optional[str] = ""

@app.post("/contract/review")
async def submit_contract(submission: ContractSubmission):
    contract_id = f"CNT-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    payload = submission.dict()
    payload["contract_id"] = contract_id
    payload["submitted_at"] = datetime.utcnow().isoformat()
    start = time.time()
    result = orchestrate_contract_review(payload)
    elapsed = round((time.time()-start)*1000)
    return {"contract_id": contract_id, "status": "under_review",
            "processing_time_ms": elapsed, "result": result}

@app.get("/contract/review/{contract_id}")
async def get_review(contract_id: str):
    from tools.all_tools import get_review_status
    return get_review_status(contract_id)

@app.get("/health")
async def health():
    return {"status": "healthy", "service": "contract-review-agent"}

def handler(event: dict, context) -> dict:
    try:
        result = orchestrate_contract_review(event.get("contract", event))
        return {"statusCode": 200, "body": json.dumps(result)}
    except Exception as e:
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}
