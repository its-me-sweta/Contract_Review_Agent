"""
Negotiation Agent — Contract Review Agent
Generates AI-powered redlines, counter-proposals, and negotiation playbooks
using the company's preferred positions and fallback positions.
"""

import json, logging
from strands import Agent
from strands.models import BedrockModel
from tools.negotiation_tools import (
    generate_redlines,
    draft_counter_proposals,
    create_negotiation_playbook,
    prioritise_negotiation_points,
    generate_alternative_language,
    track_negotiation_changes,
    produce_redlined_document,
)

logger = logging.getLogger(__name__)

NEGOTIATION_PROMPT = """You are the Negotiation Agent for a Contract Review pipeline.

Your responsibilities:
1. Generate REDLINES on problematic clauses:
   - Strikethrough text to delete
   - Underlined text to add
   - Comments explaining the rationale for each change
   - Follow standard legal redlining conventions

2. Draft COUNTER-PROPOSALS for each high-risk clause:
   Preferred position (ask): company's ideal language
   Acceptable position (get): minimum acceptable terms
   Fallback position (give): maximum concession if needed

   Example playbook positions:
   LIMITATION OF LIABILITY:
   - Ask:  "Cap at greater of 12 months fees or $500K"
   - Get:  "Cap at 12 months fees"
   - Give: "Cap at 24 months fees with carve-outs for data breach and IP infringement"

   INDEMNIFICATION:
   - Ask:  "Mutual and proportional (each party's own negligence)"
   - Get:  "Vendor indemnifies for third-party IP claims"
   - Give: "Mutual indemnification with cap equal to contract value"

3. Create NEGOTIATION PLAYBOOK:
   - Prioritised list of negotiation points (1 = must win, 5 = nice to have)
   - Concession strategy: what to give up first vs protect at all costs
   - Deal-breakers: clauses where no compromise is acceptable
   - Package deal options: trade-offs that create mutual value

4. PRIORITISE negotiation points by:
   - Business impact of the clause if unfavourable
   - Likelihood of counterparty accepting our position
   - Cost of concession vs value gained

5. Generate ALTERNATIVE LANGUAGE for each flagged clause:
   - Three alternative wordings: aggressive, standard, and conciliatory
   - Mark company positions clearly
   - Include market-standard language where applicable

6. TRACK all changes between contract versions:
   - Version comparison (v1 vs v2 vs current)
   - Changes accepted, rejected, and pending
   - Net improvement score vs initial contract

7. Produce a REDLINED DOCUMENT (DOCX format) ready for counterparty
"""


def build_negotiation_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.2, max_tokens=4096),
        system_prompt=NEGOTIATION_PROMPT,
        tools=[generate_redlines, draft_counter_proposals, create_negotiation_playbook,
               prioritise_negotiation_points, generate_alternative_language,
               track_negotiation_changes, produce_redlined_document],
        name="negotiation_agent",
    )


def negotiate_contract(contract_object: dict, clause_result: dict,
                        risk_result: dict) -> dict:
    agent = build_negotiation_agent()
    prompt = f"""
    Generate negotiation strategy and redlines for this contract:

    Contract:
    {json.dumps(contract_object, indent=2)}

    Clause Analysis:
    {json.dumps(clause_result, indent=2)}

    Risk Assessment:
    {json.dumps(risk_result, indent=2)}

    Steps:
    1. Call generate_redlines for all RED and AMBER clauses
    2. Call draft_counter_proposals with preferred/acceptable/fallback positions
    3. Call prioritise_negotiation_points (1–5 scale)
    4. Call generate_alternative_language for top-5 priority clauses
    5. Call create_negotiation_playbook with deal-breakers and concessions
    6. Call track_negotiation_changes if this is not the first version
    7. Call produce_redlined_document in DOCX format for counterparty

    Return: redlines, counter_proposals, playbook, redlined_doc_url,
            deal_breakers, priority_points
    """
    response = agent(prompt)
    logger.info("Negotiation done")
    return {"agent": "negotiation", "response": str(response)}


# ─────────────────────────────────────────────────────────────────────────────
# Approval & Execution Agent
# ─────────────────────────────────────────────────────────────────────────────

from tools.approval_tools import (
    route_for_approval,
    send_approval_request,
    collect_approval_decision,
    execute_via_docusign,
    store_executed_contract,
    update_contract_repository,
    schedule_obligation_reminders,
)

APPROVAL_PROMPT = """You are the Approval & Execution Agent for a Contract Review pipeline.

Your responsibilities:
1. ROUTE for approval based on risk level and contract value:
   - AUTO-APPROVE (LOW risk, < $10K):    No human approval needed
   - Manager approval ($10K–$50K):       Direct manager + Legal review
   - VP approval ($50K–$250K):           VP + Legal Counsel
   - CFO + Legal ($250K–$1M):            CFO + General Counsel
   - CEO + Board (> $1M or CRITICAL):    CEO + Board + External Counsel

2. Send APPROVAL REQUESTS via SES:
   - Full contract summary (1-page)
   - Risk scorecard with key findings
   - Clause analysis highlights (RED clauses only)
   - Compliance status
   - Negotiated terms vs original (what changed)
   - Recommended approval decision with legal counsel opinion
   - One-click APPROVE / REJECT / REQUEST CHANGES buttons

3. Collect APPROVAL DECISIONS:
   - Record decision with timestamp, approver, and rationale
   - Handle rejection: notify submitter with reasons
   - Handle "request changes": route back to negotiation agent
   - Handle conditional approval: add conditions to contract record

4. Execute via DOCUSIGN:
   - Create DocuSign envelope with the final contract PDF
   - Add signing order: internal signatories first, then counterparty
   - Set signing deadline (5 business days)
   - Send DocuSign invitation to all parties
   - Monitor completion and collect signed document

5. Store EXECUTED CONTRACT:
   - Save signed PDF to S3 (immutable, versioned, encrypted)
   - Record in contract repository with all metadata
   - Tag for lifecycle management (renewal alerts, expiry tracking)
   - Store in legal DMS (iManage, NetDocuments) via API

6. Update CONTRACT REPOSITORY:
   - Contract ID, parties, value, type, term, governing law
   - Key dates: start, end, renewal notice, first break
   - Obligations tracker: who owes what by when
   - Related contracts: master agreement, SOWs, amendments
   - Owner: business owner + legal owner + finance contact

7. Schedule OBLIGATION REMINDERS via EventBridge:
   - 90/60/30/14-day renewal notice reminders
   - Payment due date reminders
   - Milestone and deliverable deadlines
   - Expiry alerts with auto-renewal flag
   - Annual review / audit right triggers
"""


def build_approval_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.1, max_tokens=2048),
        system_prompt=APPROVAL_PROMPT,
        tools=[route_for_approval, send_approval_request, collect_approval_decision,
               execute_via_docusign, store_executed_contract,
               update_contract_repository, schedule_obligation_reminders],
        name="approval_execution_agent",
    )


def approve_and_execute(contract_object: dict, risk_result: dict,
                         compliance_result: dict, negotiation_result: dict) -> dict:
    agent = build_approval_agent()
    risk_score  = risk_result.get("risk_score", 0)
    contract_value = float(contract_object.get("total_value", 0))

    prompt = f"""
    Route for approval and execute this reviewed contract:

    Contract:
    {json.dumps(contract_object, indent=2)}

    Risk Score: {risk_score}
    Contract Value: ${contract_value:,.2f}
    Compliance Status: {compliance_result.get("compliance_status", "N/A")}

    Steps:
    1. Call route_for_approval based on risk_score and contract_value
    2. If not AUTO-APPROVE: call send_approval_request with full summary
    3. Call collect_approval_decision (simulate — return APPROVED/PENDING)
    4. If APPROVED: call execute_via_docusign with the final contract
    5. Call store_executed_contract in S3 and DMS
    6. Call update_contract_repository with all metadata
    7. Call schedule_obligation_reminders for key dates

    Return: approval_status, approver, docusign_envelope_id,
            contract_repo_id, obligation_reminders_set
    """
    response = agent(prompt)
    logger.info("Approval and execution done")
    return {"agent": "approval_execution", "response": str(response)}
