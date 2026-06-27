"""
Extraction Agent — Contract Review Agent
Extracts structured data from contracts using Amazon Textract,
identifies parties, dates, obligations, and key terms.
"""

import json, logging
from strands import Agent
from strands.models import BedrockModel
from tools.extraction_tools import (
    extract_contract_text,
    identify_parties,
    extract_key_dates,
    extract_financial_terms,
    extract_obligations,
    detect_governing_law,
    structure_contract_data,
)

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """You are the Extraction Agent for a Contract Review pipeline.

Your responsibilities:
1. Extract full contract text using Amazon Textract:
   - PDF: async document analysis with table detection
   - DOCX: python-docx via Lambda
   - Preserve section structure, headers, schedules, exhibits
   - Detect and extract tables (pricing tables, SLA schedules)

2. Identify CONTRACT PARTIES:
   - Legal name, address, jurisdiction, entity type (LLC, Corp, Ltd)
   - Role: Buyer/Seller, Client/Vendor, Licensor/Licensee, Employer/Employee
   - Signatory authority: verify signatories have authority to bind

3. Extract KEY DATES:
   - Effective date, execution date, commencement date
   - Term / expiry date, renewal date, termination notice period
   - Milestone dates, payment dates, delivery deadlines
   - Any "time is of the essence" clauses

4. Extract FINANCIAL TERMS:
   - Contract value, payment amounts, pricing schedules
   - Payment terms (Net-30, Net-60, milestone-based)
   - Penalty clauses, late payment fees, interest rates
   - Currency and FX exposure
   - Caps on liability (absolute amounts, % of contract value)
   - Credit limits, minimum commitments

5. Extract OBLIGATIONS:
   - Party A obligations (deliverables, timelines, standards)
   - Party B obligations (payment, cooperation, resources)
   - Mutual obligations (confidentiality, compliance, insurance)
   - Conditions precedent and conditions subsequent

6. Detect GOVERNING LAW and JURISDICTION:
   - Applicable law (state/country)
   - Dispute resolution: litigation, arbitration, mediation
   - Venue and jurisdiction clauses
   - Choice of law conflicts

7. Structure all extracted data into a canonical contract object
"""


def build_extraction_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.0, max_tokens=3072),
        system_prompt=EXTRACTION_PROMPT,
        tools=[extract_contract_text, identify_parties, extract_key_dates,
               extract_financial_terms, extract_obligations, detect_governing_law,
               structure_contract_data],
        name="extraction_agent",
    )


def extract_contract(contract: dict) -> dict:
    agent = build_extraction_agent()
    prompt = f"""
    Extract all structured data from this contract:

    {json.dumps(contract, indent=2)}

    Steps:
    1. Call extract_contract_text from the document URI
    2. Call identify_parties (both/all parties)
    3. Call extract_key_dates for all date references
    4. Call extract_financial_terms for all monetary terms
    5. Call extract_obligations for each party
    6. Call detect_governing_law and dispute resolution method
    7. Call structure_contract_data to create the canonical object

    Return: parties, dates, financials, obligations, governing_law, contract_object
    """
    response = agent(prompt)
    logger.info("Extraction done for %s", contract.get("contract_id"))
    return {"agent": "extraction", "response": str(response)}


# ─────────────────────────────────────────────────────────────────────────────
# Clause Analysis Agent
# ─────────────────────────────────────────────────────────────────────────────

from tools.clause_tools import (
    identify_clauses,
    classify_clause_risk,
    detect_missing_clauses,
    compare_to_standard,
    flag_unfavourable_terms,
    extract_definitions,
    generate_clause_report,
)

CLAUSE_PROMPT = """You are the Clause Analysis Agent for a Contract Review pipeline.

Your responsibilities:
1. IDENTIFY and SEGMENT all contract clauses:
   - Payment terms, delivery, warranties, indemnification
   - Limitation of liability, IP ownership, data protection
   - Termination, force majeure, dispute resolution
   - Confidentiality/NDA, non-compete, non-solicitation
   - Audit rights, insurance, compliance obligations
   - Assignment, change of control, amendment procedures
   - Entire agreement, severability, waiver clauses

2. CLASSIFY each clause by risk level:
   - RED (HIGH risk):    Uncapped liability, unlimited indemnity, auto-renewal
                         perpetual licence, unilateral amendment rights, IP assignment
   - AMBER (MEDIUM):     Extended payment terms, broad IP licence, high penalties,
                         wide audit rights, broad non-compete
   - GREEN (LOW):        Standard warranty disclaimers, mutual confidentiality,
                         reasonable termination notice, standard governing law

3. DETECT MISSING CLAUSES (required by company policy):
   - Data protection / GDPR clause (MANDATORY for all contracts)
   - Limitation of liability (MANDATORY)
   - Termination for convenience (MANDATORY)
   - Intellectual property ownership (MANDATORY for service contracts)
   - Insurance requirements (MANDATORY for vendor contracts > $50K)
   - Audit rights (MANDATORY for vendor contracts > $100K)

4. COMPARE to standard playbook:
   - Company standard payment terms: Net-30
   - Standard liability cap: lower of $X or 12 months fees
   - Standard IP: we own all work product
   - Standard data retention: 30 days post-termination
   - Flag any deviation from standard as "Non-Standard Clause"

5. FLAG UNFAVOURABLE TERMS:
   - Any clause that transfers unreasonable risk to our company
   - Asymmetric obligations (vendor gets more rights than buyer)
   - Evergreen renewal traps (auto-renewal without notice)
   - Broad indemnification that covers vendor's own negligence

6. EXTRACT DEFINITIONS section:
   - All defined terms and their meanings
   - Identify circular definitions or ambiguous definitions

7. Generate a CLAUSE ANALYSIS REPORT with risk heatmap
"""


def build_clause_agent() -> Agent:
    return Agent(
        model=BedrockModel(model_id="us.amazon.nova-pro-v1:0", region_name="us-east-1",
                           temperature=0.0, max_tokens=3072),
        system_prompt=CLAUSE_PROMPT,
        tools=[identify_clauses, classify_clause_risk, detect_missing_clauses,
               compare_to_standard, flag_unfavourable_terms, extract_definitions,
               generate_clause_report],
        name="clause_analysis_agent",
    )


def analyse_clauses(contract_object: dict, contract_type: str) -> dict:
    agent = build_clause_agent()
    prompt = f"""
    Perform comprehensive clause analysis for this {contract_type} contract:

    Contract Object:
    {json.dumps(contract_object, indent=2)}

    Steps:
    1. Call identify_clauses to segment and label all contract clauses
    2. Call classify_clause_risk for each clause (RED/AMBER/GREEN)
    3. Call detect_missing_clauses against the mandatory clause list for {contract_type}
    4. Call compare_to_standard to flag deviations from company playbook
    5. Call flag_unfavourable_terms for asymmetric or high-risk provisions
    6. Call extract_definitions from the definitions section
    7. Call generate_clause_report with the full clause risk heatmap

    Return: clauses list, red_clauses, amber_clauses, missing_clauses,
            non_standard_clauses, definitions, clause_risk_score
    """
    response = agent(prompt)
    logger.info("Clause analysis done for contract")
    return {"agent": "clause_analysis", "response": str(response)}
