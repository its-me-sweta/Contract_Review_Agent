# Contract Review Agent
## Multi-Agent AI Legal Pipeline | Strands Agents SDK + Amazon Bedrock Nova Pro

> **Author:** Sweta Jha | AWS Community Builder | [community.aws/@swetajha](https://community.aws/@swetajha)

## Pipeline
```
Contract → Extraction → Clause Analysis → Risk Assessment →
Compliance → Negotiation Redlines → Approval → DocuSign Execution
```

## Contract Types
VENDOR | EMPLOYMENT | CUSTOMER | PARTNERSHIP | REGULATORY | IP | REAL_ESTATE

## Risk-Based Approval Tiers
| Risk/Value | Approver |
|---|---|
| LOW / < $10K | Auto-approve |
| MEDIUM / $10K–$50K | Manager + Legal |
| HIGH / $50K–$250K | VP + Legal Counsel |
| HIGH / $250K–$1M | CFO + General Counsel |
| CRITICAL / > $1M | CEO + Board + External |

## Quick Start
```bash
pip install -r requirements.txt
uvicorn main:app --reload
```
