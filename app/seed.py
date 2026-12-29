"""Demo data: a published scoring rubric, synthetic workspaces and synthetic AI use cases.

No customer data. The labelled set is written for this project (see README: it is a regression
check for the offline classifier, not an independent validation).
"""

from __future__ import annotations

from app.store import Store

# Published rubric. Each line is cited by id in every score. The *0 lines are the base line,
# cited when a dimension has no matching evidence in the description.
RUBRIC = [
    {"id": "V0", "dimension": "value", "text": "Value: no quantified benefit stated (base score 1)", "keywords": []},
    {"id": "V1", "dimension": "value", "text": "Value: revenue, sales or conversion uplift is stated", "keywords": ["revenue", "sales", "upsell", "conversion", "spend"]},
    {"id": "V2", "dimension": "value", "text": "Value: cost saving or cycle-time reduction is stated", "keywords": ["cost", "saving", "cycle time", "hours", "reorder", "reduce"]},
    {"id": "V3", "dimension": "value", "text": "Value: many customers, branches or segments are affected", "keywords": ["millions", "thousands", "all customers", "every branch", "all branches", "segment"]},
    {"id": "R0", "dimension": "risk", "text": "Risk: no risk factor stated (base score 1)", "keywords": []},
    {"id": "R1", "dimension": "risk", "text": "Risk: uses regulated or personal data", "keywords": ["credit", "personal", "regulated", "kyc", "income", "fraud"]},
    {"id": "R2", "dimension": "risk", "text": "Risk: makes or influences a customer-facing decision", "keywords": ["advice", "approve", "decline", "customer-facing", "offer", "refund"]},
    {"id": "R3", "dimension": "risk", "text": "Risk: acts without human review", "keywords": ["autonomous", "without review", "executes", "automatically", "on its own", "takes action"]},
    {"id": "D0", "dimension": "readiness", "text": "Readiness: no readiness evidence stated (base score 1)", "keywords": []},
    {"id": "D1", "dimension": "readiness", "text": "Readiness: data is available in an existing platform", "keywords": ["existing data", "warehouse", "data is available", "clean data", "platform"]},
    {"id": "D2", "dimension": "readiness", "text": "Readiness: a pilot or proof of concept has run", "keywords": ["pilot", "proof of concept", "prototype", "sandbox"]},
    {"id": "D3", "dimension": "readiness", "text": "Readiness: an owner or sponsor and a documented process exist", "keywords": ["owner", "sponsor", "process is documented", "documented process"]},
]

# Labelled set: (description, expected kind). Synthetic business descriptions.
LABELLED = [
    ("Forecast next-quarter card spend per customer segment for marketing budgets", "predictive"),
    ("Predict which mortgage applicants will default within twelve months", "predictive"),
    ("Classify inbound complaints by product and urgency for the contact centre", "predictive"),
    ("Detect anomalous wire transfers and flag them to a fraud analyst", "predictive"),
    ("Autonomous agent that reads disputed card claims, plans steps, and executes refunds up to 50 dollars", "agentic"),
    ("Multi-step assistant that drafts a loan pre-approval pack and calls the credit tool", "agentic"),
    ("Workflow agent that reconciles branch cash positions and posts corrections on its own", "agentic"),
    ("Forecast branch footfall; when a threshold is crossed a workflow agent books extra cash delivery", "hybrid"),
    ("Propensity model scores savings customers, then an agent drafts personalised offers", "hybrid"),
    ("Churn prediction for credit card holders with monthly retention reports", "predictive"),
    ("Agent that plans and executes weekly collections calls using a dialler tool", "agentic"),
    ("Anomaly detection on payment velocity with alerts sent to the risk desk", "predictive"),
    ("Agent that answers branch staff questions from policy documents and opens tickets via a workflow tool", "agentic"),
    ("Score small business loan applications on repayment risk", "predictive"),
    ("Forecast ATM cash demand and the agent automatically reorders cash from the vault", "hybrid"),
    ("Recommend the next best product for each customer from transaction patterns", "predictive"),
    ("Autonomous investigator that gathers evidence across systems and takes action on low-risk alerts", "agentic"),
    ("Classify suspicious documents for KYC refresh and route them to a reviewer", "predictive"),
    ("Multi-agent workflow that onboards SME clients and executes account opening steps", "agentic"),
    ("Predict call volume by hour to plan the contact-centre rota", "predictive"),
    ("Agent drafts monthly board commentary from the finance warehouse", "agentic"),
    ("Forecast liquidity gaps and a workflow agent prepares the treasury action list", "hybrid"),
    ("Score merchant transactions for chargeback likelihood", "predictive"),
    ("Autonomous agent that negotiates fee waivers with customers without review", "agentic"),
    ("Predict arrears for auto loans and classify accounts into three collection tiers", "predictive"),
    ("Agent that plans branch refurbishment schedules using the facilities tool and books contractors", "agentic"),
    ("Anomaly scoring of login sessions with a step-up challenge issued by the agent", "hybrid"),
    ("Predict the probability that a mortgage prepayment occurs next month", "predictive"),
    ("Agent handles overdraft fee disputes end to end: plans, checks policy, executes the refund", "agentic"),
    ("Workflow agent escalates vulnerable-customer flags to case managers and updates the CRM tool", "agentic"),
]

WORKSPACES = [
    {"id": "WS-STRATEGY", "name": "Retail strategy office", "status": "active"},
    {"id": "WS-SUSPENDED", "name": "Suspended pilot workspace", "status": "suspended"},
]

DEMO_PORTFOLIO_ID = "PF-DEMO"


def labelled_use_cases() -> list[dict]:
    return [
        {"id": f"UC-{i:03d}", "name": f"Demo use case {i}", "description": text}
        for i, (text, _) in enumerate(LABELLED, start=1)
    ]


def generate_use_cases(n: int) -> list[dict]:
    """Deterministic synthetic use cases for load and reproducibility tests."""
    parts = [
        "Forecast monthly demand for product line {k}",
        "Autonomous agent that handles queue {k} and executes actions on its own",
        "Score cases in portfolio {k} with a pilot and a documented process",
        "Cost saving of thousands of hours for branch group {k} using the warehouse platform",
    ]
    return [
        {"id": f"GEN-{i:03d}", "name": f"Generated use case {i}", "description": parts[i % len(parts)].format(k=i)}
        for i in range(1, n + 1)
    ]


def seed(store: Store) -> None:
    if store.get("workspace", WORKSPACES[0]["id"]) is not None:
        return
    for ws in WORKSPACES:
        store.put("workspace", ws)
    for line in RUBRIC:
        store.put("rubric", line)
    from app.tools import create_portfolio

    create_portfolio(store, WORKSPACES[0]["id"], "Demo portfolio (synthetic)", labelled_use_cases(),
                     portfolio_id=DEMO_PORTFOLIO_ID)
