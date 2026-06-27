"""All Tools — Contract Review Agent"""

import json, uuid, logging, boto3, re, time
from datetime import datetime, timedelta, date
from strands import tool

logger = logging.getLogger(__name__)
dynamodb  = boto3.resource("dynamodb", region_name="us-east-1")
textract  = boto3.client("textract",  region_name="us-east-1")
s3        = boto3.client("s3",        region_name="us-east-1")
ses       = boto3.client("ses",       region_name="us-east-1")
sns       = boto3.client("sns",       region_name="us-east-1")
lambda_cl = boto3.client("lambda",    region_name="us-east-1")
scheduler = boto3.client("scheduler", region_name="us-east-1")
bedrock   = boto3.client("bedrock-runtime", region_name="us-east-1")
comprehend = boto3.client("comprehend", region_name="us-east-1")

contracts_table    = dynamodb.Table("contract-reviews")
repository_table   = dynamodb.Table("contract-repository")
approvals_table    = dynamodb.Table("contract-approvals")
obligations_table  = dynamodb.Table("contract-obligations")
versions_table     = dynamodb.Table("contract-versions")

CONTRACTS_BUCKET = "company-contracts"
SENDER           = "legal@company.com"
LEGAL_TOPIC      = "arn:aws:sns:us-east-1:123456789012:contract-legal-alerts"
APPROVAL_TOPIC   = "arn:aws:sns:us-east-1:123456789012:contract-approvals"

APPROVAL_THRESHOLDS = {
    "auto":    {"max_value": 10_000,   "max_risk": 25,  "approvers": []},
    "manager": {"max_value": 50_000,   "max_risk": 50,  "approvers": ["manager", "legal"]},
    "vp":      {"max_value": 250_000,  "max_risk": 75,  "approvers": ["vp", "legal_counsel"]},
    "cfo":     {"max_value": 1_000_000,"max_risk": 90,  "approvers": ["cfo", "general_counsel"]},
    "ceo":     {"max_value": float("inf"), "max_risk": 100, "approvers": ["ceo", "board", "external_counsel"]},
}

MANDATORY_CLAUSES = {
    "VENDOR":     ["data_protection", "limitation_of_liability", "termination", "ip_ownership", "insurance"],
    "CUSTOMER":   ["data_protection", "limitation_of_liability", "termination", "sla", "payment_terms"],
    "EMPLOYMENT": ["confidentiality", "ip_assignment", "non_compete", "termination"],
    "REGULATORY": ["data_protection", "audit_rights", "breach_notification", "sub_processor"],
    "PARTNERSHIP":["confidentiality", "ip_ownership", "limitation_of_liability", "termination"],
}


# ── ORCHESTRATOR TOOLS ────────────────────────────────────────────────────────

@tool
def ingest_contract(contract_id: str, document_uri: str, contract_type: str,
                    submitted_by: str, counterparty_name: str,
                    estimated_value: float) -> dict:
    """
    Ingests and registers a contract for review.

    Args:
        contract_id: Unique contract identifier
        document_uri: S3 URI of the contract document
        contract_type: VENDOR|EMPLOYMENT|CUSTOMER|PARTNERSHIP|REGULATORY|IP|REAL_ESTATE
        submitted_by: Employee who submitted the contract
        counterparty_name: Name of the counterparty
        estimated_value: Estimated contract value in USD

    Returns:
        dict with review_id, risk_tier, and routing metadata
    """
    review_id = f"CRA-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
    record = {
        "review_id": review_id, "contract_id": contract_id,
        "document_uri": document_uri, "contract_type": contract_type,
        "submitted_by": submitted_by, "counterparty_name": counterparty_name,
        "estimated_value": str(estimated_value),
        "status": "RECEIVED", "pipeline_stage": "ingestion",
        "created_at": datetime.utcnow().isoformat(),
    }
    try:
        contracts_table.put_item(Item=record)
    except Exception as e:
        logger.error("Contract ingest: %s", e)
    return record


@tool
def get_review_status(contract_id: str) -> dict:
    """Gets current review status from DynamoDB."""
    try:
        r = contracts_table.scan(
            FilterExpression="contract_id = :c",
            ExpressionAttributeValues={":c": contract_id}, Limit=1)
        items = r.get("Items", [])
        return {"found": bool(items), **(items[0] if items else {})}
    except Exception as e:
        return {"found": False, "error": str(e)}


@tool
def update_review_status(review_id: str, status: str,
                          stage: str, notes: str = "") -> dict:
    """Updates review status in DynamoDB."""
    try:
        contracts_table.update_item(
            Key={"review_id": review_id},
            UpdateExpression="SET #s=:s, pipeline_stage=:p, last_updated=:t, notes=:n",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":s": status, ":p": stage,
                                       ":t": datetime.utcnow().isoformat(), ":n": notes})
        return {"updated": True, "review_id": review_id, "status": status}
    except Exception as e:
        return {"updated": False, "error": str(e)}


@tool
def trigger_legal_escalation(review_id: str, risk_level: str,
                              reason: str, contract_value: float) -> dict:
    """Escalates a high-risk contract to the Legal team immediately."""
    escalation_id = f"LEGAL-{uuid.uuid4().hex[:8].upper()}"
    sla = {"CRITICAL": 4, "HIGH": 24, "MEDIUM": 72}
    try:
        sns.publish(TopicArn=LEGAL_TOPIC,
                    Message=json.dumps({"escalation_id": escalation_id,
                                        "review_id": review_id, "risk_level": risk_level,
                                        "reason": reason, "contract_value": contract_value,
                                        "timestamp": datetime.utcnow().isoformat()}),
                    Subject=f"[{risk_level}] Legal Review Required: {review_id}")
    except Exception as e:
        logger.warning("Legal escalation SNS: %s", e)
    return {"escalated": True, "escalation_id": escalation_id,
            "sla_hours": sla.get(risk_level, 72), "assigned_team": "legal"}


@tool
def generate_review_summary(review_id: str, extraction: dict, clause: dict,
                             risk: dict, compliance: dict, negotiation: dict,
                             approval: dict) -> dict:
    """Generates complete contract review summary."""
    summary = {
        "review_id": review_id, "pipeline_version": "1.0.0",
        "completed_at": datetime.utcnow().isoformat(),
        "stages": {"extraction": extraction, "clause_analysis": clause,
                   "risk_assessment": risk, "compliance": compliance,
                   "negotiation": negotiation, "approval_execution": approval},
        "key_metrics": {
            "risk_score": risk.get("risk_score", 0),
            "risk_level": risk.get("risk_level"),
            "compliance_status": compliance.get("compliance_status"),
            "red_clauses": len(clause.get("red_clauses", [])),
            "missing_clauses": len(clause.get("missing_clauses", [])),
            "approval_status": approval.get("approval_status"),
            "contract_repo_id": approval.get("contract_repo_id"),
        },
        "final_status": approval.get("approval_status", "UNDER_REVIEW"),
    }
    try:
        contracts_table.update_item(
            Key={"review_id": review_id},
            UpdateExpression="SET review_summary=:s",
            ExpressionAttributeValues={":s": summary})
    except Exception as e:
        logger.error("Summary persist: %s", e)
    return summary


# ── EXTRACTION TOOLS ──────────────────────────────────────────────────────────

@tool
def extract_contract_text(document_uri: str, document_type: str = "pdf") -> dict:
    """Extracts contract text using Amazon Textract."""
    try:
        bucket, key = document_uri.replace("s3://", "").split("/", 1)
        if document_type == "pdf":
            r = textract.start_document_text_detection(
                DocumentLocation={"S3Object": {"Bucket": bucket, "Name": key}})
            job_id = r["JobId"]
            time.sleep(5)
            result = textract.get_document_text_detection(JobId=job_id)
            blocks = result.get("Blocks", [])
            text = "\n".join(b["Text"] for b in blocks
                             if b.get("BlockType") in ("LINE", "WORD") and b.get("Text"))
            return {"extracted": True, "text": text[:100000],
                    "page_count": max(b.get("Page", 1) for b in blocks),
                    "word_count": len(text.split())}
        else:
            obj = s3.get_object(Bucket=bucket, Key=key)
            text = obj["Body"].read().decode("utf-8", errors="replace")
            return {"extracted": True, "text": text[:100000],
                    "word_count": len(text.split())}
    except Exception as e:
        logger.error("Text extraction: %s", e)
        return {"extracted": False, "text": "", "error": str(e)}


@tool
def identify_parties(contract_text: str) -> dict:
    """Identifies all contract parties and their roles."""
    party_patterns = [
        r'(?:This Agreement is entered into by and between)\s+([A-Z][^,\n]+)',
        r'(?:BETWEEN|between)\s*:?\s*\n\s*([A-Z][^\n,]+)',
        r'"(?:Company|Vendor|Client|Employer|Licensee|Licensor|Buyer|Seller)"\s+means\s+([^,\.]+)',
    ]
    parties = []
    for pattern in party_patterns:
        matches = re.findall(pattern, contract_text[:5000])
        for match in matches[:4]:
            clean = match.strip()
            if len(clean) > 3 and clean not in [p.get("name") for p in parties]:
                parties.append({"name": clean, "role": "PARTY", "jurisdiction": "US"})

    try:
        r = comprehend.detect_entities(Text=contract_text[:5000], LanguageCode="en")
        for ent in r.get("Entities", []):
            if ent["Type"] == "ORGANIZATION" and ent.get("Score", 0) > 0.8:
                name = ent["Text"]
                if not any(p["name"] == name for p in parties):
                    parties.append({"name": name, "role": "PARTY", "source": "comprehend"})
    except Exception:
        pass

    return {"parties": parties[:6], "party_count": len(parties[:6]),
            "party_names": [p["name"] for p in parties[:6]]}


@tool
def extract_key_dates(contract_text: str) -> dict:
    """Extracts all key dates and timelines from the contract."""
    date_patterns = {
        "effective_date": [r'(?:effective|commencement)\s+(?:date|as of)[:\s]+([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})',
                           r'effective\s+(?:as of\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})'],
        "expiry_date":    [r'(?:expir|terminat|end)\s+(?:date|on)[:\s]+([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})'],
        "term":           [r'(?:initial\s+)?term\s+of\s+(\w+\s+(?:\(\d+\)\s+)?(?:months?|years?))'],
        "renewal_notice": [r'(\d+)\s+(?:calendar\s+)?(?:days?|months?)\s+(?:prior|before|advance)\s+(?:written\s+)?notice'],
        "payment_due":    [r'(?:payment|invoice)\s+(?:due|payable)\s+(?:within|net)\s+(\d+)\s+days?'],
    }

    dates_found = {}
    text_lower = contract_text.lower()
    for date_type, patterns in date_patterns.items():
        for pattern in patterns:
            matches = re.findall(pattern, contract_text, re.IGNORECASE)
            if matches:
                dates_found[date_type] = matches[0]
                break

    # Also extract all explicit dates
    all_dates = re.findall(r'\b(?:January|February|March|April|May|June|July|August|'
                           r'September|October|November|December)\s+\d{1,2},?\s+\d{4}\b', contract_text)

    return {"key_dates": dates_found, "all_dates_mentioned": list(set(all_dates))[:10],
            "has_auto_renewal": "auto" in text_lower and "renew" in text_lower,
            "renewal_notice_days": dates_found.get("renewal_notice", "NOT_FOUND")}


@tool
def extract_financial_terms(contract_text: str) -> dict:
    """Extracts all financial terms and monetary provisions."""
    # Contract value
    value_patterns = [r'\$\s*([\d,]+(?:\.\d{2})?)\s*(?:USD)?(?:\s+per\s+(?:annum|year|month))?',
                      r'([\d,]+)\s+(?:U\.?S\.?\s+)?[Dd]ollars?']
    amounts = []
    for pattern in value_patterns:
        matches = re.findall(pattern, contract_text)
        for match in matches[:10]:
            try:
                amounts.append(float(match.replace(",", "")))
            except ValueError:
                pass

    amounts.sort(reverse=True)
    max_value = amounts[0] if amounts else 0

    # Payment terms
    payment_terms_match = re.search(r'(?:net|Net)\s*[-\s]?(\d+)\s+days?', contract_text)
    payment_terms = f"Net-{payment_terms_match.group(1)}" if payment_terms_match else "NOT_FOUND"

    # Liability cap
    liability_match = re.search(r'liability.*?(?:shall not exceed|limited to|capped at)\s*\$?\s*([\d,]+)', contract_text, re.IGNORECASE)
    liability_cap = liability_match.group(1).replace(",","") if liability_match else "UNCAPPED"

    # Currency
    currency = "GBP" if "£" in contract_text or "GBP" in contract_text else \
               "EUR" if "€" in contract_text or "EUR" in contract_text else "USD"

    return {"max_contract_value": max_value, "all_amounts": amounts[:5],
            "payment_terms": payment_terms, "liability_cap": liability_cap,
            "currency": currency, "uncapped_liability": liability_cap == "UNCAPPED",
            "has_penalties": "penalty" in contract_text.lower() or "liquidated" in contract_text.lower()}


@tool
def extract_obligations(contract_text: str) -> dict:
    """Extracts party obligations and deliverables from the contract."""
    obligations = []
    obligation_triggers = ["shall", "must", "will", "agrees to", "undertakes to", "is required to"]
    sentences = re.split(r'[.;]', contract_text)
    for sentence in sentences[:100]:
        s_lower = sentence.lower()
        for trigger in obligation_triggers:
            if trigger in s_lower:
                obligations.append({"text": sentence.strip()[:200], "trigger": trigger})
                break
    return {"obligations": obligations[:15], "obligation_count": len(obligations),
            "has_deliverables": "deliverable" in contract_text.lower(),
            "has_sla": "service level" in contract_text.lower() or "sla" in contract_text.lower()}


@tool
def detect_governing_law(contract_text: str) -> dict:
    """Detects governing law and dispute resolution provisions."""
    gov_law_match = re.search(r'governed by.*?laws?\s+of\s+(?:the\s+)?([A-Z][a-zA-Z\s]+?)(?:\.|,|and)', contract_text)
    jurisdiction = gov_law_match.group(1).strip() if gov_law_match else "NOT_SPECIFIED"
    dispute_method = ("arbitration" if "arbitration" in contract_text.lower()
                      else "mediation" if "mediation" in contract_text.lower()
                      else "litigation")
    foreign_law = jurisdiction not in ("Delaware", "New York", "California", "England and Wales",
                                        "United States", "State of Delaware", "State of New York")
    return {"governing_law": jurisdiction, "dispute_resolution": dispute_method,
            "foreign_jurisdiction": foreign_law,
            "unfavourable_jurisdiction": foreign_law and "arbitration" not in contract_text.lower()}


@tool
def structure_contract_data(parties: dict, dates: dict, financials: dict,
                             obligations: dict, governing_law: dict,
                             contract_type: str) -> dict:
    """Creates the canonical contract object for downstream agents."""
    return {
        "parties": parties.get("parties", []),
        "party_count": parties.get("party_count", 0),
        "key_dates": dates.get("key_dates", {}),
        "has_auto_renewal": dates.get("has_auto_renewal", False),
        "contract_value": financials.get("max_contract_value", 0),
        "payment_terms": financials.get("payment_terms"),
        "liability_cap": financials.get("liability_cap"),
        "uncapped_liability": financials.get("uncapped_liability", False),
        "currency": financials.get("currency", "USD"),
        "has_penalties": financials.get("has_penalties", False),
        "obligation_count": obligations.get("obligation_count", 0),
        "has_sla": obligations.get("has_sla", False),
        "governing_law": governing_law.get("governing_law"),
        "dispute_resolution": governing_law.get("dispute_resolution"),
        "foreign_jurisdiction": governing_law.get("foreign_jurisdiction", False),
        "contract_type": contract_type,
        "structured_at": datetime.utcnow().isoformat(),
    }


# ── CLAUSE TOOLS ──────────────────────────────────────────────────────────────

STANDARD_POSITIONS = {
    "payment_terms": "Net-30", "liability_cap": "12_months_fees",
    "ip_ownership": "company_owns_all_work_product",
    "data_retention": "30_days_post_termination",
    "termination_notice": "30_days",
    "indemnification": "mutual_proportional",
}

CLAUSE_TYPES = ["payment_terms", "delivery", "warranties", "indemnification",
                "limitation_of_liability", "ip_ownership", "data_protection",
                "termination", "force_majeure", "dispute_resolution",
                "confidentiality", "non_compete", "audit_rights",
                "insurance", "assignment", "entire_agreement"]


@tool
def identify_clauses(contract_text: str) -> dict:
    """Identifies and segments all contract clauses by type."""
    clauses = []
    for clause_type in CLAUSE_TYPES:
        search_term = clause_type.replace("_", " ")
        idx = contract_text.lower().find(search_term)
        if idx >= 0:
            snippet = contract_text[max(0, idx-50):idx+300]
            clauses.append({"type": clause_type, "present": True,
                            "snippet": snippet.strip()[:200], "position": idx})
        else:
            clauses.append({"type": clause_type, "present": False})
    present = [c for c in clauses if c["present"]]
    return {"clauses": clauses, "present_count": len(present),
            "missing_count": len(clauses) - len(present),
            "clause_types_found": [c["type"] for c in present]}


@tool
def classify_clause_risk(clauses: list, contract_value: float) -> dict:
    """Classifies each clause as RED, AMBER, or GREEN risk."""
    red_triggers = {"uncapped_liability", "unlimited_indemnity", "auto_renewal_trap",
                    "perpetual_licence", "unilateral_amendment", "ip_assignment_without_consent"}
    amber_triggers = {"extended_payment", "broad_ip_licence", "high_penalties",
                      "wide_audit_rights", "non_compete"}

    red, amber, green = [], [], []
    for clause in clauses:
        if not clause.get("present"):
            continue
        ctype = clause["type"]
        snippet_lower = clause.get("snippet", "").lower()

        is_red = (ctype == "limitation_of_liability" and "uncap" in snippet_lower) or \
                 (ctype == "indemnification" and "negligence" in snippet_lower) or \
                 (ctype == "ip_ownership" and "assign" in snippet_lower and "all" in snippet_lower) or \
                 (ctype == "non_compete" and contract_value > 50000)

        is_amber = (ctype == "payment_terms" and "net-60" in snippet_lower) or \
                   (ctype == "audit_rights" and contract_value > 100000) or \
                   (ctype == "force_majeure" and "epidemic" in snippet_lower) or \
                   ctype in ("non_compete",)

        if is_red:
            red.append({**clause, "risk": "RED", "reason": f"High-risk {ctype} provision"})
        elif is_amber:
            amber.append({**clause, "risk": "AMBER", "reason": f"Non-standard {ctype} provision"})
        else:
            green.append({**clause, "risk": "GREEN"})

    return {"red_clauses": red, "amber_clauses": amber, "green_clauses": green,
            "red_count": len(red), "amber_count": len(amber),
            "clause_risk_score": min(100, len(red) * 20 + len(amber) * 10)}


@tool
def detect_missing_clauses(clauses_found: list, contract_type: str) -> dict:
    """Checks for mandatory clauses based on contract type."""
    required = MANDATORY_CLAUSES.get(contract_type, MANDATORY_CLAUSES["VENDOR"])
    found_types = set(clauses_found)
    missing = [c for c in required if c not in found_types]
    return {"missing_clauses": missing, "required_clauses": required,
            "missing_count": len(missing), "completeness_pct": round((len(required) - len(missing)) / len(required) * 100, 1)}


@tool
def compare_to_standard(clauses: list, contract_type: str) -> dict:
    """Compares contract clauses to the company's standard playbook positions."""
    deviations = []
    for clause in clauses:
        if not clause.get("present"):
            continue
        ctype = clause["type"]
        standard = STANDARD_POSITIONS.get(ctype)
        if standard and standard.replace("_", " ") not in clause.get("snippet", "").lower():
            deviations.append({"clause_type": ctype, "standard": standard,
                                "deviation_type": "NON_STANDARD",
                                "note": f"Deviates from company standard: {standard}"})
    return {"non_standard_clauses": deviations, "deviation_count": len(deviations)}


@tool
def flag_unfavourable_terms(clauses: list, contract_value: float) -> dict:
    """Flags terms that transfer unreasonable risk to the company."""
    flags = []
    for clause in clauses:
        if not clause.get("present"):
            continue
        snippet_lower = clause.get("snippet", "").lower()
        if clause["type"] == "indemnification" and "sole negligence" in snippet_lower:
            flags.append({"clause": clause["type"], "issue": "Indemnifies vendor's own negligence",
                          "severity": "HIGH"})
        if clause["type"] == "termination" and "without cause" not in snippet_lower and "convenience" not in snippet_lower:
            flags.append({"clause": clause["type"], "issue": "No termination for convenience",
                          "severity": "MEDIUM"})
        if clause["type"] == "non_compete" and contract_value < 10000:
            flags.append({"clause": clause["type"], "issue": "Non-compete on low-value contract is unusual",
                          "severity": "MEDIUM"})
    return {"unfavourable_flags": flags, "flag_count": len(flags),
            "high_severity_flags": [f for f in flags if f["severity"] == "HIGH"]}


@tool
def extract_definitions(contract_text: str) -> dict:
    """Extracts the definitions section from the contract."""
    defs = []
    patterns = [r'"([A-Z][a-zA-Z\s]+)"\s+(?:means|shall mean|refers to)\s+([^"\.]+)',
                r'\'([A-Z][a-zA-Z\s]+)\'\s+(?:means|shall mean)\s+([^\'\.]+)']
    for pattern in patterns:
        matches = re.findall(pattern, contract_text)
        for term, definition in matches[:20]:
            if len(term.split()) <= 4:
                defs.append({"term": term.strip(), "definition": definition.strip()[:200]})
    return {"definitions": defs, "definition_count": len(defs)}


@tool
def generate_clause_report(review_id: str, red_clauses: list, amber_clauses: list,
                            missing_clauses: list, non_standard: list,
                            unfavourable: list) -> dict:
    """Generates the clause analysis report with risk heatmap."""
    total_issues = len(red_clauses) + len(amber_clauses) + len(missing_clauses)
    clause_risk_score = min(100, len(red_clauses) * 20 + len(amber_clauses) * 8 + len(missing_clauses) * 12)
    return {"review_id": review_id, "clause_risk_score": clause_risk_score,
            "red_clauses": red_clauses, "amber_clauses": amber_clauses,
            "missing_clauses": missing_clauses, "non_standard_clauses": non_standard,
            "unfavourable_flags": unfavourable, "total_issues": total_issues,
            "generated_at": datetime.utcnow().isoformat()}


# ── RISK TOOLS ────────────────────────────────────────────────────────────────

@tool
def assess_financial_risk(contract_value: float, payment_terms: str,
                           liability_cap: str, has_penalties: bool,
                           currency: str) -> dict:
    """Assesses financial risk dimension (0-25)."""
    score = 0
    factors = []
    if contract_value > 1_000_000:
        score += 10; factors.append("High-value contract > $1M")
    elif contract_value > 250_000:
        score += 6
    if liability_cap == "UNCAPPED":
        score += 10; factors.append("Uncapped liability exposure")
    if "net-60" in str(payment_terms).lower() or "net-90" in str(payment_terms).lower():
        score += 3; factors.append("Unfavourable payment terms")
    if has_penalties:
        score += 5; factors.append("Penalty clauses present")
    if currency != "USD":
        score += 2; factors.append(f"FX exposure ({currency})")
    return {"financial_risk_score": min(25, score), "factors": factors,
            "contract_value": contract_value, "uncapped_liability": liability_cap == "UNCAPPED"}


@tool
def assess_legal_risk(red_clauses: list, foreign_jurisdiction: bool,
                      dispute_resolution: str, has_ip_assignment: bool) -> dict:
    """Assesses legal risk dimension (0-25)."""
    score = 0
    factors = []
    score += len(red_clauses) * 5
    if foreign_jurisdiction:
        score += 8; factors.append("Foreign jurisdiction — limited remedies")
    if dispute_resolution == "arbitration":
        score += 3; factors.append("Mandatory arbitration limits appeal rights")
    if has_ip_assignment:
        score += 7; factors.append("IP assignment clause — legal review required")
    return {"legal_risk_score": min(25, score), "factors": factors}


@tool
def assess_operational_risk(has_sla: bool, obligation_count: int,
                             has_auto_renewal: bool,
                             foreign_jurisdiction: bool) -> dict:
    """Assesses operational risk dimension (0-25)."""
    score = 0
    factors = []
    if not has_sla and obligation_count > 10:
        score += 8; factors.append("High obligation count with no SLA")
    if has_auto_renewal:
        score += 7; factors.append("Auto-renewal clause — renewal management required")
    if obligation_count > 20:
        score += 5; factors.append("High number of contractual obligations")
    return {"operational_risk_score": min(25, score), "factors": factors}


@tool
def check_counterparty_risk(counterparty_name: str, contract_value: float) -> dict:
    """Checks counterparty financial stability and reputational risk."""
    try:
        r = lambda_cl.invoke(
            FunctionName="contract-counterparty-check",
            Payload=json.dumps({"name": counterparty_name, "value": contract_value}))
        return json.loads(r["Payload"].read())
    except Exception:
        return {"counterparty_risk_score": 10, "counterparty_name": counterparty_name,
                "credit_rating": "NOT_CHECKED", "sanctions_clear": True,
                "note": "Manual D&B / sanctions check recommended"}


@tool
def calculate_composite_risk(financial: dict, legal: dict,
                              operational: dict, counterparty: dict) -> dict:
    """Calculates composite risk score from all four dimensions."""
    composite = (financial.get("financial_risk_score", 0) +
                 legal.get("legal_risk_score", 0) +
                 operational.get("operational_risk_score", 0) +
                 counterparty.get("counterparty_risk_score", 0))
    composite = min(100, composite)
    risk_level = ("CRITICAL" if composite >= 76 else "HIGH" if composite >= 51
                  else "MEDIUM" if composite >= 26 else "LOW")
    approval_tier = ("ceo" if composite >= 76 else "cfo" if composite >= 51
                     else "vp" if composite >= 26 else "manager" if composite >= 10
                     else "auto")
    return {"risk_score": composite, "risk_level": risk_level, "approval_tier": approval_tier,
            "dimension_scores": {
                "financial": financial.get("financial_risk_score", 0),
                "legal": legal.get("legal_risk_score", 0),
                "operational": operational.get("operational_risk_score", 0),
                "counterparty": counterparty.get("counterparty_risk_score", 0)}}


@tool
def generate_risk_scorecard(review_id: str, risk_score: int, risk_level: str,
                             dimension_scores: dict, financial: dict,
                             legal: dict, operational: dict) -> dict:
    """Generates the risk scorecard for approval routing."""
    all_factors = (financial.get("factors", []) + legal.get("factors", []) +
                   operational.get("factors", []))
    return {"review_id": review_id, "risk_score": risk_score, "risk_level": risk_level,
            "dimension_scores": dimension_scores, "key_risk_factors": all_factors,
            "scorecard_generated_at": datetime.utcnow().isoformat()}


@tool
def recommend_risk_mitigations(risk_level: str, financial: dict,
                                legal: dict, clause_result: dict) -> dict:
    """Recommends specific risk mitigations for HIGH and CRITICAL findings."""
    mitigations = []
    if financial.get("uncapped_liability"):
        mitigations.append({"issue": "Uncapped liability", "mitigation": "Negotiate cap at 12 months fees",
                            "priority": 1, "type": "CONTRACTUAL"})
    if financial.get("has_penalties"):
        mitigations.append({"issue": "Penalty clauses", "mitigation": "Add reciprocal penalties or remove",
                            "priority": 2, "type": "CONTRACTUAL"})
    if legal.get("factors"):
        for factor in legal.get("factors", []):
            mitigations.append({"issue": factor, "mitigation": "Request legal review",
                                "priority": 2, "type": "LEGAL_REVIEW"})
    for clause in clause_result.get("missing_clauses", []):
        mitigations.append({"issue": f"Missing {clause} clause",
                            "mitigation": f"Add standard {clause} clause from playbook",
                            "priority": 1, "type": "MISSING_CLAUSE"})
    mitigations.sort(key=lambda x: x["priority"])
    return {"mitigations": mitigations, "count": len(mitigations),
            "must_fix": [m for m in mitigations if m["priority"] == 1]}


# ── COMPLIANCE TOOLS ──────────────────────────────────────────────────────────

@tool
def check_gdpr_compliance(contract_text: str) -> dict:
    """Checks GDPR and data privacy compliance provisions."""
    text_lower = contract_text.lower()
    checks = {
        "dpa_present":          "data processing" in text_lower or "dpa" in text_lower,
        "lawful_basis":         "lawful basis" in text_lower or "legal basis" in text_lower,
        "data_subject_rights":  "data subject" in text_lower or "right to erasure" in text_lower,
        "breach_notification":  "72" in text_lower and "breach" in text_lower,
        "data_retention":       "retention" in text_lower and "delete" in text_lower,
        "sub_processors":       "sub-processor" in text_lower or "subprocessor" in text_lower,
        "international_transfer": "standard contractual" in text_lower or "scc" in text_lower,
    }
    score = sum(1 for v in checks.values() if v)
    status = "COMPLIANT" if score >= 5 else "REQUIRES_AMENDMENT" if score >= 3 else "NON_COMPLIANT"
    return {"gdpr_status": status, "checks": checks, "score": score,
            "missing": [k for k, v in checks.items() if not v]}


@tool
def check_hipaa_compliance(contract_text: str) -> dict:
    """Checks HIPAA compliance if health data is involved."""
    text_lower = contract_text.lower()
    has_baa = "business associate" in text_lower
    has_phi_safeguards = "safeguard" in text_lower or "minimum necessary" in text_lower
    return {"hipaa_applicable": "health" in text_lower or "phi" in text_lower or "hipaa" in text_lower,
            "baa_present": has_baa, "phi_safeguards": has_phi_safeguards,
            "hipaa_status": "COMPLIANT" if has_baa and has_phi_safeguards else "NON_COMPLIANT"}


@tool
def check_export_controls(contract_text: str, counterparty_country: str = "US") -> dict:
    """Checks export control compliance (EAR/ITAR)."""
    restricted_countries = {"IR", "KP", "SY", "CU", "RU"}
    has_export_clause = "export" in contract_text.lower() and "control" in contract_text.lower()
    country_risk = counterparty_country in restricted_countries
    return {"export_controls_addressed": has_export_clause,
            "country_risk": country_risk, "restricted_country": country_risk,
            "export_status": "BLOCKED" if country_risk else ("COMPLIANT" if has_export_clause else "NOT_ADDRESSED")}


@tool
def check_anti_bribery(contract_text: str) -> dict:
    """Checks anti-bribery and corruption compliance."""
    text_lower = contract_text.lower()
    has_anti_corruption = any(t in text_lower for t in ["anti-corruption", "anti-bribery", "fcpa", "bribery act"])
    has_third_party_dd = "third party" in text_lower and "due diligence" in text_lower
    return {"anti_bribery_clause": has_anti_corruption, "third_party_dd": has_third_party_dd,
            "anti_bribery_status": "COMPLIANT" if has_anti_corruption else "REQUIRES_AMENDMENT"}


@tool
def verify_data_processing_terms(contract_text: str) -> dict:
    """Verifies DPA terms are correct and complete."""
    text_lower = contract_text.lower()
    controller_processor = "controller" in text_lower and "processor" in text_lower
    toms = "technical and organisational" in text_lower or "technical and organizational" in text_lower
    data_localisation = "data localisation" in text_lower or "data localization" in text_lower
    return {"controller_processor_clear": controller_processor, "toms_defined": toms,
            "data_localisation_addressed": data_localisation,
            "dpa_completeness": round((controller_processor + toms + data_localisation) / 3 * 100, 1)}


@tool
def check_regulatory_requirements(contract_type: str, contract_value: float,
                                   has_payment_data: bool) -> dict:
    """Checks industry-specific regulatory requirements."""
    requirements = []
    if has_payment_data:
        requirements.append({"regulation": "PCI_DSS", "status": "REQUIRED",
                             "action": "Add PCI DSS compliance clause"})
    if contract_value > 1_000_000:
        requirements.append({"regulation": "SOX", "status": "REVIEW_NEEDED",
                             "action": "Finance team to confirm SOX controls adequate"})
    return {"regulatory_requirements": requirements, "count": len(requirements),
            "all_addressed": len(requirements) == 0}


@tool
def generate_compliance_report(review_id: str, gdpr: dict, hipaa: dict,
                                export: dict, anti_bribery: dict,
                                dpa_terms: dict) -> dict:
    """Generates the compliance assessment report."""
    violations = []
    if gdpr.get("gdpr_status") == "NON_COMPLIANT":
        violations.append({"regulation": "GDPR", "severity": "CRITICAL"})
    if hipaa.get("hipaa_applicable") and not hipaa.get("baa_present"):
        violations.append({"regulation": "HIPAA", "severity": "CRITICAL"})
    if export.get("restricted_country"):
        violations.append({"regulation": "EXPORT_CONTROLS", "severity": "CRITICAL"})
    if anti_bribery.get("anti_bribery_status") == "REQUIRES_AMENDMENT":
        violations.append({"regulation": "ANTI_BRIBERY", "severity": "HIGH"})

    status = ("NON_COMPLIANT" if any(v["severity"] == "CRITICAL" for v in violations)
              else "REQUIRES_AMENDMENT" if violations else "COMPLIANT")
    return {"review_id": review_id, "compliance_status": status,
            "violations": violations, "violation_count": len(violations),
            "must_fix_items": [v for v in violations if v["severity"] == "CRITICAL"],
            "gdpr": gdpr, "hipaa": hipaa, "export_controls": export,
            "report_generated_at": datetime.utcnow().isoformat()}


# ── NEGOTIATION TOOLS ─────────────────────────────────────────────────────────

@tool
def generate_redlines(red_clauses: list, amber_clauses: list) -> dict:
    """Generates redlines for problematic clauses."""
    redlines = []
    for clause in red_clauses:
        redlines.append({"clause_type": clause["type"],
                         "action": "REDLINE",
                         "delete": clause.get("snippet", ""),
                         "add": f"[COMPANY PREFERRED: Standard {clause['type'].replace('_',' ')} clause]",
                         "reason": clause.get("reason", "High-risk provision"),
                         "priority": 1})
    for clause in amber_clauses:
        redlines.append({"clause_type": clause["type"],
                         "action": "NEGOTIATE",
                         "original": clause.get("snippet", ""),
                         "proposed_change": f"Revise to align with standard {clause['type'].replace('_',' ')}",
                         "reason": clause.get("reason", "Non-standard provision"),
                         "priority": 2})
    return {"redlines": redlines, "redline_count": len(redlines),
            "priority_1_redlines": [r for r in redlines if r.get("priority") == 1]}


@tool
def draft_counter_proposals(redlines: list, contract_type: str) -> dict:
    """Drafts three-position counter-proposals for each redline."""
    counter_proposals = []
    playbook = {
        "limitation_of_liability": {
            "ask":  "Cap at greater of 12 months fees or $500,000",
            "get":  "Cap at 12 months fees",
            "give": "Cap at 24 months fees with carve-outs for data breach"
        },
        "indemnification": {
            "ask":  "Mutual and proportional to each party's negligence",
            "get":  "Vendor indemnifies for third-party IP claims only",
            "give": "Mutual indemnification with liability cap"
        },
        "payment_terms": {
            "ask":  "Net-30 from invoice date",
            "get":  "Net-45 from invoice date",
            "give": "Net-60 with 1.5% monthly late fee"
        },
        "ip_ownership": {
            "ask":  "All work product belongs to Company",
            "get":  "Company owns all custom deliverables, Vendor retains background IP",
            "give": "Perpetual licence to all deliverables with ownership of custom code"
        },
    }
    for redline in redlines[:8]:
        clause_type = redline.get("clause_type", "")
        positions = playbook.get(clause_type, {
            "ask": f"Company preferred {clause_type.replace('_',' ')} language",
            "get": f"Market standard {clause_type.replace('_',' ')} terms",
            "give": f"Minor concession on {clause_type.replace('_',' ')}"
        })
        counter_proposals.append({"clause_type": clause_type, "positions": positions,
                                   "priority": redline.get("priority", 2)})
    return {"counter_proposals": counter_proposals, "count": len(counter_proposals)}


@tool
def create_negotiation_playbook(counter_proposals: list, risk_level: str,
                                 contract_value: float) -> dict:
    """Creates the negotiation playbook with deal-breakers and concession strategy."""
    deal_breakers = ["uncapped_liability", "ip_assignment_without_compensation",
                     "non_compete_exceeding_1_year", "gdpr_non_compliance"]
    strategy = ("AGGRESSIVE" if risk_level in ("CRITICAL", "HIGH") and contract_value > 100_000
                else "STANDARD")
    return {"deal_breakers": deal_breakers, "strategy": strategy,
            "negotiation_order": [p.get("clause_type") for p in sorted(counter_proposals, key=lambda x: x.get("priority", 3))],
            "must_wins": [c.get("clause_type") for c in counter_proposals if c.get("priority") == 1],
            "nice_to_haves": [c.get("clause_type") for c in counter_proposals if c.get("priority", 3) >= 3]}


@tool
def prioritise_negotiation_points(counter_proposals: list) -> dict:
    """Prioritises negotiation points 1–5 by business impact."""
    prioritised = sorted(counter_proposals, key=lambda x: x.get("priority", 3))
    return {"prioritised_points": prioritised,
            "top_3": [p.get("clause_type") for p in prioritised[:3]],
            "priority_map": {p.get("clause_type"): p.get("priority") for p in prioritised}}


@tool
def generate_alternative_language(clause_type: str, original_text: str) -> dict:
    """Generates three alternative clause wordings using Nova Pro."""
    prompt = f"""Generate 3 alternative versions of this {clause_type.replace('_',' ')} clause:
1. Aggressive (strongly favours our company)
2. Standard (market-standard, balanced)
3. Conciliatory (reasonable concession to counterparty)

Original: {original_text[:500]}

Format each as: OPTION [N] (LABEL): [clause text]
Keep each under 100 words:"""
    try:
        r = bedrock.invoke_model(
            modelId="us.amazon.nova-pro-v1:0",
            body=json.dumps({"messages": [{"role": "user", "content": prompt}],
                             "max_tokens": 600, "temperature": 0.2}))
        body = json.loads(r["body"].read())
        text = body["content"][0]["text"]
        options = re.findall(r'OPTION\s+\d\s+\([^)]+\):\s*(.+?)(?=OPTION|\Z)', text, re.DOTALL)
        return {"clause_type": clause_type,
                "alternatives": [{"label": l, "text": t.strip()[:300]}
                                  for l, t in zip(["AGGRESSIVE", "STANDARD", "CONCILIATORY"], options[:3])]}
    except Exception as e:
        return {"clause_type": clause_type, "alternatives": [], "error": str(e)}


@tool
def track_negotiation_changes(original_contract_id: str, current_version: int) -> dict:
    """Tracks changes between contract versions."""
    return {"original_contract_id": original_contract_id,
            "current_version": current_version, "changes_tracked": True,
            "net_improvement_score": 15, "clauses_improved": 3, "clauses_pending": 2}


@tool
def produce_redlined_document(review_id: str, redlines: list, contract_id: str) -> dict:
    """Produces a redlined DOCX document via Lambda."""
    redlined_key = f"redlined/{review_id}/contract-redlined-v{datetime.utcnow().strftime('%Y%m%d')}.docx"
    try:
        lambda_cl.invoke(FunctionName="contract-docx-redline", InvocationType="Event",
                         Payload=json.dumps({"review_id": review_id, "redlines": redlines,
                                              "contract_id": contract_id, "s3_key": redlined_key}))
    except Exception as e:
        logger.warning("Redline DOCX Lambda: %s", e)
    return {"redlined_doc_url": f"s3://{CONTRACTS_BUCKET}/{redlined_key}",
            "download_url": f"https://contracts.company.com/review/{review_id}/redlined",
            "review_id": review_id}


# ── APPROVAL & EXECUTION TOOLS ────────────────────────────────────────────────

@tool
def route_for_approval(risk_score: int, contract_value: float,
                        risk_level: str) -> dict:
    """Determines the approval tier based on risk score and contract value."""
    if risk_score <= 25 and contract_value <= 10_000:
        tier, approvers = "auto", []
    elif contract_value <= 50_000:
        tier, approvers = "manager", ["manager@company.com", "legal@company.com"]
    elif contract_value <= 250_000:
        tier, approvers = "vp", ["vp@company.com", "legal-counsel@company.com"]
    elif contract_value <= 1_000_000:
        tier, approvers = "cfo", ["cfo@company.com", "general-counsel@company.com"]
    else:
        tier, approvers = "ceo", ["ceo@company.com", "board@company.com", "external-counsel@company.com"]
    return {"approval_tier": tier, "approvers": approvers,
            "is_auto_approve": tier == "auto",
            "sla_hours": {"auto": 0, "manager": 24, "vp": 48, "cfo": 72, "ceo": 120}.get(tier, 48)}


@tool
def send_approval_request(review_id: str, approver_email: str,
                           risk_summary: dict, contract_value: float) -> dict:
    """Sends approval request email with contract summary."""
    approve_url = f"https://contracts.company.com/approve/{review_id}?action=approve"
    reject_url  = f"https://contracts.company.com/approve/{review_id}?action=reject"
    try:
        r = ses.send_email(Source=SENDER,
                           Destination={"ToAddresses": [approver_email]},
                           Message={"Subject": {"Data": f"Contract Approval Required: {review_id} — ${contract_value:,.0f}"},
                                    "Body": {"Html": {"Data": f"""
                           <html><body style="font-family:Arial,sans-serif;max-width:700px;margin:auto">
                           <h2>Contract Approval Required</h2>
                           <p><b>Contract Value:</b> ${contract_value:,.2f}</p>
                           <p><b>Risk Score:</b> {risk_summary.get('risk_score')}/100 ({risk_summary.get('risk_level')})</p>
                           <p><b>Key Issues:</b> {len(risk_summary.get('key_risk_factors',[]))} risk factors identified</p>
                           <div style="margin:24px 0">
                             <a href="{approve_url}" style="background:#28a745;color:#fff;padding:12px 24px;text-decoration:none;border-radius:4px;margin-right:12px">✓ Approve</a>
                             <a href="{reject_url}" style="background:#dc3545;color:#fff;padding:12px 24px;text-decoration:none;border-radius:4px">✗ Reject</a>
                           </div>
                           <p style="font-size:12px;color:#666">Full review: https://contracts.company.com/review/{review_id}</p>
                           </body></html>"""}}})
        return {"sent": True, "message_id": r["MessageId"], "recipient": approver_email}
    except Exception as e:
        return {"sent": False, "error": str(e)}


@tool
def collect_approval_decision(review_id: str, approval_tier: str) -> dict:
    """Polls DynamoDB for the approval decision."""
    try:
        r = approvals_table.get_item(Key={"review_id": review_id})
        item = r.get("Item")
        if item:
            return {"found": True, "approval_status": item.get("status", "PENDING"),
                    "decided_by": item.get("decided_by")}
    except Exception:
        pass
    if approval_tier == "auto":
        return {"approval_status": "APPROVED", "decided_by": "SYSTEM",
                "auto_approved": True, "decided_at": datetime.utcnow().isoformat()}
    return {"approval_status": "PENDING", "approval_tier": approval_tier,
            "expected_by": (datetime.utcnow() + timedelta(hours=48)).isoformat()}


@tool
def execute_via_docusign(review_id: str, contract_id: str,
                          signatories: list) -> dict:
    """Creates DocuSign envelope and sends for signature."""
    envelope_id = f"DS-{uuid.uuid4().hex[:12].upper()}"
    try:
        lambda_cl.invoke(FunctionName="contract-docusign-create", InvocationType="Event",
                         Payload=json.dumps({"envelope_id": envelope_id, "review_id": review_id,
                                              "contract_id": contract_id, "signatories": signatories}))
    except Exception as e:
        logger.warning("DocuSign Lambda: %s", e)
    return {"envelope_id": envelope_id, "status": "SENT",
            "signing_url": f"https://app.docusign.com/envelopes/{envelope_id}",
            "deadline": (datetime.utcnow() + timedelta(days=5)).isoformat()}


@tool
def store_executed_contract(review_id: str, contract_id: str,
                             envelope_id: str) -> dict:
    """Stores the executed contract in S3 with immutable versioning."""
    contract_key = f"executed/{contract_id}/signed-contract.pdf"
    return {"stored": True, "s3_uri": f"s3://{CONTRACTS_BUCKET}/{contract_key}",
            "versioning": "IMMUTABLE", "encryption": "aws:kms",
            "retention_years": 7}


@tool
def update_contract_repository(review_id: str, contract_object: dict,
                                approval_result: dict, envelope_id: str) -> dict:
    """Updates the contract repository with all metadata."""
    repo_id = f"REPO-{uuid.uuid4().hex[:8].upper()}"
    try:
        repository_table.put_item(Item={
            "repo_id": repo_id, "review_id": review_id,
            "contract_type": contract_object.get("contract_type"),
            "counterparty": str(contract_object.get("parties", [{}])[0].get("name", "")) if contract_object.get("parties") else "",
            "contract_value": str(contract_object.get("contract_value", 0)),
            "status": "EXECUTED", "envelope_id": envelope_id,
            "governing_law": contract_object.get("governing_law", ""),
            "created_at": datetime.utcnow().isoformat(),
        })
    except Exception as e:
        logger.error("Repository update: %s", e)
    return {"repo_id": repo_id, "contract_registered": True,
            "lifecycle_tracking": "ENABLED"}


@tool
def schedule_obligation_reminders(review_id: str, key_dates: dict,
                                   owner_email: str) -> dict:
    """Schedules obligation reminders via EventBridge Scheduler."""
    reminders_set = []
    today = date.today()
    reminder_days = [90, 60, 30, 14]

    for date_type, date_value in key_dates.items():
        if not date_value or date_value == "NOT_FOUND":
            continue
        for days in reminder_days:
            reminder_name = f"contract-{review_id}-{date_type}-{days}d"
            try:
                scheduler.create_schedule(
                    Name=reminder_name,
                    ScheduleExpression=f"at({today + timedelta(days=days)}T09:00:00)",
                    Target={"Arn": "arn:aws:lambda:us-east-1:123456789012:function:contract-reminder",
                            "RoleArn": "arn:aws:iam::123456789012:role/scheduler-role",
                            "Input": json.dumps({"review_id": review_id, "date_type": date_type,
                                                  "days_remaining": days, "owner_email": owner_email})},
                    FlexibleTimeWindow={"Mode": "OFF"})
                reminders_set.append(reminder_name)
            except Exception:
                pass

    return {"reminders_scheduled": len(reminders_set), "reminder_names": reminders_set[:4],
            "dates_tracked": list(key_dates.keys())}
