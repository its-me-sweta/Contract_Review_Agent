"""
Orchestrator Agent — Contract Review Agent
Coordinates the full contract review pipeline:
Extraction → Classification → Clause Analysis → Risk Assessment →
Compliance Check → Negotiation → Approval → Execution
"""

import json, logging
from strands import Agent
from strands.models import BedrockModel
from tools.orchestrator_tools import (
    ingest_contract,
    get_review_status,
    update_review_status,
    trigger_legal_escalation,
    generate_review_summary,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Orchestrator Agent for a multi-agent Contract Review pipeline.

Your responsibilities:
1. Receive contracts from multiple channels:
   - DocuSign webhooks, email attachments, S3 uploads, API submissions
   - Supported formats: PDF, DOCX, ODT, HTML, plain text

2. Classify and route by contract type:
   - VENDOR:      Supplier/vendor agreements, MSAs, SOWs, purchase orders
   - EMPLOYMENT:  Offer letters, NDAs, non-competes, IP assignments
   - CUSTOMER:    Sales contracts, SLAs, enterprise agreements
   - PARTNERSHIP: JVs, reseller agreements, channel partner deals
   - REGULATORY:  Data processing agreements (DPA), BAA (HIPAA), SCCs
   - IP:          Licensing, software, patent, trademark agreements
   - REAL_ESTATE: Office leases, facility agreements

3. Coordinate six specialist agents in sequence:
   Extraction → Clause Analysis → Risk Assessment →
   Compliance → Negotiation → Approval → Execution

4. Apply risk-based review routing:
   - CRITICAL risk: Immediate Legal team escalation + VP approval
   - HIGH risk:     Legal review + senior counsel sign-off
   - MEDIUM risk:   Standard legal review + manager approval
   - LOW risk:      Auto-approve with standard terms check

5. Enforce review SLAs:
   - CRITICAL: 4-hour response
   - HIGH:     24-hour review
   - MEDIUM:   3-business-day review
   - LOW:      5-business-day review or auto-approve

6. Maintain full audit trail (SOX/GDPR compliant) in DynamoDB
7. Track contract metadata in contract repository for lifecycle management
"""


def build_orchestrator() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.0, max_tokens=2048),
        system_prompt=SYSTEM_PROMPT,
        tools=[ingest_contract, get_review_status, update_review_status,
               trigger_legal_escalation, generate_review_summary],
        name="orchestrator_agent",
    )


def orchestrate_contract_review(payload: dict) -> dict:
    agent = build_orchestrator()
    prompt = f"""
    Process this contract through the full review pipeline.

    Contract:
    {json.dumps(payload, indent=2)}

    Steps:
    1. Call ingest_contract to register and classify the contract
    2. Call get_review_status to check for related contracts
    3. If CRITICAL or HIGH risk: call trigger_legal_escalation immediately
    4. Coordinate all review agents in sequence
    5. Call generate_review_summary with all agent outputs
    """
    response = agent(prompt)
    logger.info("Contract review complete for %s", payload.get("contract_id"))
    return {"agent": "orchestrator", "response": str(response)}
