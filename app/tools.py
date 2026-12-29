"""Tools the scorer may call. Plain Python: the agent loop, the REST API and the MCP server all call these.

Each tool declares the permission it needs in TOOL_PERMISSIONS; the agent checks it before every call.
Tools never take a workspace from model output: the caller passes the workspace the gateway verified.
Only write_ranking writes, and it runs only from an explicit run request.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from typing import Any, Protocol

from app.llm import ScoringModel
from app.seed import RUBRIC
from app.store import Store

TOOL_PERMISSIONS = {
    "list_use_cases": "portfolio:read",
    "read_use_case": "portfolio:read",
    "classify_use_case": "portfolio:read",
    "score_criteria": "portfolio:read",
    "write_ranking": "ranking:write",
}
ALL_SCOPES = frozenset(TOOL_PERMISSIONS.values())
RUBRIC_BY_ID = {line["id"]: line for line in RUBRIC}
BASE_LINE = {"value": "V0", "risk": "R0", "readiness": "D0"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

CARD_RE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")


class ObjectSource(Protocol):
    def read(self, key: str) -> str: ...


class S3Source:
    """Reads an object from Amazon S3. Used only when PORTFOLIO_S3_BUCKET is set; not used in tests."""

    def __init__(self, bucket: str) -> None:
        import boto3

        self._bucket = bucket
        self._s3 = boto3.client("s3")

    def read(self, key: str) -> str:
        obj = self._s3.get_object(Bucket=self._bucket, Key=key)
        return obj["Body"].read().decode("utf-8")


def mask_sensitive(text: str) -> str:
    """Mask card numbers, emails and phone numbers before any reply, trace or stored summary."""
    text = CARD_RE.sub(lambda m: "**** **** **** " + re.sub(r"\D", "", m.group(0))[-4:], text)
    text = EMAIL_RE.sub("[email masked]", text)
    return PHONE_RE.sub("[phone masked]", text)


def parse_upload(content: str, fmt: str) -> list[dict[str, str]]:
    """Parse a CSV (columns id,name,description) or JSON list of the same objects."""
    if fmt == "json":
        try:
            rows = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError("JSON upload is not valid JSON") from exc
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("JSON upload must be a list of objects")
    elif fmt == "csv":
        rows = list(csv.DictReader(io.StringIO(content)))
    else:
        raise ValueError("format must be csv or json")
    out = []
    for row in rows:
        uc_id, name, desc = str(row.get("id", "")).strip(), str(row.get("name", "")).strip(), str(row.get("description", "")).strip()
        if not ID_RE.match(uc_id):
            raise ValueError(f"invalid use case id: {uc_id[:40]!r}")
        if not desc or len(desc) > 2000:
            raise ValueError(f"use case {uc_id} needs a description of 1 to 2000 characters")
        out.append({"id": uc_id, "name": name[:120] or uc_id, "description": desc})
    if len({r["id"] for r in out}) != len(out):
        raise ValueError("use case ids must be unique in a portfolio")
    return out


def get_workspace(store: Store, workspace_id: str) -> dict[str, Any] | None:
    ws = store.get("workspace", workspace_id)
    return ws if ws and ws.get("status") == "active" else None


def create_portfolio(store: Store, workspace_id: str, name: str, use_cases: list[dict[str, str]],
                     min_count: int = 20, max_count: int = 100, portfolio_id: str | None = None) -> dict[str, Any]:
    if not (min_count <= len(use_cases) <= max_count):
        raise ValueError(f"a portfolio holds {min_count} to {max_count} use cases, got {len(use_cases)}")
    pid = portfolio_id or f"PF-{hashlib.sha256((workspace_id + name + str(len(use_cases))).encode()).hexdigest()[:8].upper()}"
    for uc in use_cases:
        store.put("use_case", {"id": f"{pid}:{uc['id']}", "portfolio_id": pid, "use_case_id": uc["id"],
                               "name": uc["name"], "description": uc["description"]})
    return store.put("portfolio", {"id": pid, "workspace_id": workspace_id, "name": name[:120],
                                   "use_case_count": len(use_cases)})


def get_portfolio(store: Store, workspace_id: str, portfolio_id: str) -> dict[str, Any] | None:
    """Deny by default: a portfolio owned by another workspace is reported as not found."""
    pf = store.get("portfolio", portfolio_id)
    if pf is None or pf["workspace_id"] != workspace_id:
        return None
    return pf


def list_use_cases(store: Store, portfolio_id: str) -> list[dict[str, Any]]:
    return sorted((u for u in store.list("use_case") if u["portfolio_id"] == portfolio_id), key=lambda u: u["use_case_id"])


def read_use_case(store: Store, portfolio_id: str, use_case_id: str) -> dict[str, Any] | None:
    return store.get("use_case", f"{portfolio_id}:{use_case_id}")


def classify_use_case(model: ScoringModel, use_case: dict[str, Any]) -> dict[str, str]:
    kind, reason = model.classify(use_case["description"])
    return {"use_case_id": use_case["use_case_id"], "kind": kind, "reason": reason}


def score_criteria(model: ScoringModel, use_case: dict[str, Any]) -> dict[str, Any]:
    """Score value, risk and readiness 1 to 5. Each score cites the rubric lines it rests on."""
    matched = model.matched_rubric_lines(use_case["description"])
    scores: dict[str, Any] = {"use_case_id": use_case["use_case_id"], "model_version": model.name}
    for dimension, base in BASE_LINE.items():
        lines = [i for i in matched if RUBRIC_BY_ID[i]["dimension"] == dimension]
        citations = lines or [base]
        scores[dimension] = {"score": min(5, 1 + 2 * len(lines)),
                             "citations": [{"rubric_id": c, "text": RUBRIC_BY_ID[c]["text"]} for c in citations]}
    return scores


def composite(scores: dict[str, Any]) -> float:
    return round(0.5 * scores["value"]["score"] + 0.3 * (6 - scores["risk"]["score"]) + 0.2 * scores["readiness"]["score"], 2)


def one_page_summary(use_case: dict[str, Any], classification: dict[str, str], scores: dict[str, Any]) -> str:
    lines = [
        f"{use_case['use_case_id']} {use_case['name']}",
        f"Kind: {classification['kind']} ({classification['reason']})",
        f"Value {scores['value']['score']}, risk {scores['risk']['score']}, readiness {scores['readiness']['score']}",
    ]
    for dimension in BASE_LINE:
        for c in scores[dimension]["citations"]:
            lines.append(f"  [{c['rubric_id']}] {c['text']}")
    lines.append(f"Description: {use_case['description']}")
    return mask_sensitive("\n".join(lines))


def write_ranking(store: Store, portfolio_id: str, scored: list[dict[str, Any]], model_version: str) -> dict[str, Any]:
    """Idempotent: the ranking record has one id per portfolio, so a re-run overwrites it with the same content."""
    items = sorted(
        ({"use_case_id": s["use_case_id"], "composite": composite(s["scores"]), "kind": s["kind"],
          "reason": s["reason"], "scores": s["scores"]} for s in scored),
        key=lambda i: (-i["composite"], i["use_case_id"]),
    )
    digest = hashlib.sha256(json.dumps(sorted(s["use_case_id"] for s in scored)).encode() + model_version.encode())
    for rank, item in enumerate(items, start=1):
        item["rank"] = rank
    return store.put("ranking", {"id": portfolio_id, "items": items, "model_version": model_version,
                                 "input_digest": digest.hexdigest()[:16]})
