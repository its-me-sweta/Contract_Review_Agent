"""
Risk Assessment Agent — Contract Review Agent
Scores contract risk across financial, legal, operational, and reputational
dimensions using a multi-factor risk model.
"""

import json, logging
from strands import Agent
from strands.models import BedrockModel
from tools.risk_tools import (
    assess_financial_risk,
    assess_legal_risk,
    assess_operational_risk,
    check_counterparty_risk,
    calculate_composite_risk,
    generate_risk_scorecard,
    recommend_risk_mitigations,
)

logger = logging.getLogger(__name__)

RISK_PROMPT = """You are the Risk Assessment Agent for a Contract Review pipeline.

Your responsibilities:
1. Assess FINANCIAL RISK:
   - Contract value vs company revenue (% exposure)
   - Uncapped or high liability exposure (> $1M threshold)
   - Payment terms disadvantageous (> Net-60, milestone without holdback)
   - Currency risk (non-USD contracts without FX hedging clause)
   - Penalty clauses that could significantly exceed contract value
   - Credit risk: counterparty ability to pay (Dun & Bradstreet score)
   - Total financial risk score: 0–25

2. Assess LEGAL RISK:
   - Unfavourable governing law (foreign jurisdiction with limited remedies)
   - Mandatory arbitration with limited appeal rights
   - Broad indemnification clauses covering vendor negligence
   - IP assignment clauses that transfer our IP without restriction
   - Non-compete clauses that restrict business activities
   - Liquidated damages that are punitive rather than compensatory
   - Total legal risk score: 0–25

3. Assess OPERATIONAL RISK:
   - Tight delivery deadlines with significant penalties
   - Dependency on single vendor/supplier (concentration risk)
   - Technology lock-in (proprietary formats, no data portability)
   - Unclear or missing SLAs with no remedy mechanism
   - Broad force majeure that exempts vendor from obligations
   - Audit rights that allow disruptive third-party audits
   - Total operational risk score: 0–25

4. Check COUNTERPARTY RISK:
   - Credit rating and financial stability (D&B / Moody's)
   - Litigation history (public court records check)
   - Regulatory sanctions or enforcement actions
   - Industry blacklists or debarment lists
   - Ownership structure (subsidiary, shell company, sanctioned owner)
   - Total counterparty risk score: 0–25

5. Calculate COMPOSITE RISK SCORE (0–100):
   Financial (25%) + Legal (25%) + Operational (25%) + Counterparty (25%)

6. Generate RISK SCORECARD with component breakdown:
   - 0–25:   LOW → Standard review, auto-approve with conditions
   - 26–50:  MEDIUM → Legal review required
   - 51–75:  HIGH → Senior counsel + VP approval
   - 76–100: CRITICAL → CEO/Board approval + external counsel

7. Recommend RISK MITIGATIONS:
   - Specific contractual protections to add
   - Liability caps to negotiate
   - Payment protections (escrow, performance bond, parent guarantee)
"""


def build_risk_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.0, max_tokens=2048),
        system_prompt=RISK_PROMPT,
        tools=[assess_financial_risk, assess_legal_risk, assess_operational_risk,
               check_counterparty_risk, calculate_composite_risk,
               generate_risk_scorecard, recommend_risk_mitigations],
        name="risk_assessment_agent",
    )


def assess_risk(contract_object: dict, clause_result: dict) -> dict:
    agent = build_risk_agent()
    prompt = f"""
    Perform comprehensive risk assessment for this contract:

    Contract:
    {json.dumps(contract_object, indent=2)}

    Clause Analysis:
    {json.dumps(clause_result, indent=2)}

    Steps:
    1. Call assess_financial_risk with contract value and payment terms
    2. Call assess_legal_risk with clause analysis and governing law
    3. Call assess_operational_risk with obligations and SLAs
    4. Call check_counterparty_risk with counterparty details
    5. Call calculate_composite_risk from all four dimension scores
    6. Call generate_risk_scorecard with breakdown and verdict
    7. Call recommend_risk_mitigations for each HIGH/CRITICAL finding

    Return: risk_score, risk_level, dimension_scores, mitigations, approval_tier
    """
    response = agent(prompt)
    logger.info("Risk assessment done")
    return {"agent": "risk_assessment", "response": str(response)}


# ─────────────────────────────────────────────────────────────────────────────
# Compliance Agent
# ─────────────────────────────────────────────────────────────────────────────

from tools.compliance_tools import (
    check_gdpr_compliance,
    check_hipaa_compliance,
    check_export_controls,
    check_anti_bribery,
    verify_data_processing_terms,
    check_regulatory_requirements,
    generate_compliance_report,
)

COMPLIANCE_PROMPT = """You are the Compliance Agent for a Contract Review pipeline.

Your responsibilities:
1. Check GDPR/Privacy COMPLIANCE:
   - Data Processing Agreement (DPA) present and complete
   - Lawful basis for data processing identified
   - Data subject rights obligations (access, erasure, portability)
   - International data transfer mechanisms (SCCs, BCRs, adequacy)
   - Data breach notification obligations (72-hour rule)
   - Data retention and deletion requirements
   - Sub-processor disclosure and consent

2. Check HIPAA COMPLIANCE (if healthcare data involved):
   - Business Associate Agreement (BAA) in place
   - PHI safeguards: administrative, physical, technical
   - Breach notification requirements
   - Minimum necessary standard
   - Patient rights provisions

3. Check EXPORT CONTROLS (EAR/ITAR):
   - Technology transfer restrictions
   - Deemed export provisions
   - Denied party screening
   - Country restrictions (sanctioned jurisdictions)
   - End-use and end-user certifications

4. Check ANTI-BRIBERY/CORRUPTION (FCPA/UK Bribery Act):
   - Anti-corruption representations and warranties
   - Third-party due diligence provisions
   - Gift and entertainment restrictions
   - Record-keeping requirements
   - Audit and investigation rights

5. Verify DATA PROCESSING TERMS:
   - Controller/Processor designation is correct
   - Technical and organisational measures (TOMs) defined
   - Data localisation requirements
   - Approved sub-processors list
   - Return/destruction of data on termination

6. Check INDUSTRY-SPECIFIC REGULATORY requirements:
   - PCI DSS (if payment card data)
   - SOX (if financial controls)
   - SOC 2 (if SaaS/cloud services)
   - FCA/SEC (if financial services)

7. Generate COMPLIANCE REPORT with:
   - COMPLIANT / NON-COMPLIANT / REQUIRES_AMENDMENT per regulation
   - Specific remediation actions required
   - Priority: MUST FIX (block contract) vs SHOULD FIX vs RECOMMENDED
"""


def build_compliance_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.0, max_tokens=2048),
        system_prompt=COMPLIANCE_PROMPT,
        tools=[check_gdpr_compliance, check_hipaa_compliance, check_export_controls,
               check_anti_bribery, verify_data_processing_terms,
               check_regulatory_requirements, generate_compliance_report],
        name="compliance_agent",
    )


def check_compliance(contract_object: dict, contract_type: str) -> dict:
    agent = build_compliance_agent()
    prompt = f"""
    Check regulatory compliance for this {contract_type} contract:

    Contract:
    {json.dumps(contract_object, indent=2)}

    Steps:
    1. Call check_gdpr_compliance (mandatory for all contracts involving data)
    2. If contract involves health data: call check_hipaa_compliance
    3. If technology/export is involved: call check_export_controls
    4. Call check_anti_bribery for FCPA/UK Bribery Act compliance
    5. Call verify_data_processing_terms if DPA is present
    6. Call check_regulatory_requirements for industry-specific rules
    7. Call generate_compliance_report with all findings

    Return: compliance_status, violations, must_fix_items, compliance_score
    """
    response = agent(prompt)
    logger.info("Compliance check done")
    return {"agent": "compliance", "response": str(response)}
