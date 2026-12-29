"""Model adapter. The scorer needs two calls: `classify` (predictive, agentic or hybrid) and
`matched_rubric_lines` (which published rubric lines the description evidences).

OfflineModel is deterministic (keyword rules over the published rubric), used for tests and the demo.
BedrockModel calls Amazon Bedrock Converse when PORTFOLIO_MODEL_PROVIDER=bedrock. Not used in tests.
"""

from __future__ import annotations

import json
import re
from typing import Protocol

from app.config import Settings
from app.seed import RUBRIC

PREDICTIVE_MARKERS = ("forecast", "predict", "propensity", "churn", "anomal", "classif", "score")
AGENTIC_MARKERS = ("autonomous", "multi-step", "multi-agent", "plans", "plan steps", "takes action",
                   "tool", "workflow", "executes", "execute", "on its own", "negotiat", "agent")


class ModelError(RuntimeError):
    """The model could not answer. The run reports this as failed, never as success."""


def _has_marker(text: str, marker: str) -> bool:
    # Word-start match, so "classif" matches "classify" and "tool" matches "toolkit".
    return re.search(rf"\b{re.escape(marker)}", text) is not None


class ScoringModel(Protocol):
    name: str

    def classify(self, description: str) -> tuple[str, str]: ...
    def matched_rubric_lines(self, description: str) -> list[str]: ...


class OfflineModel:
    name = "offline-rubric-v1"

    def classify(self, description: str) -> tuple[str, str]:
        text = description.lower()
        predictive = [m for m in PREDICTIVE_MARKERS if _has_marker(text, m)]
        agentic = [m for m in AGENTIC_MARKERS if _has_marker(text, m)]
        if predictive and agentic:
            return "hybrid", f"predictive markers ({', '.join(predictive)}) and agentic markers ({', '.join(agentic)})"
        if agentic:
            return "agentic", f"agentic markers: {', '.join(agentic)}"
        if predictive:
            return "predictive", f"predictive markers: {', '.join(predictive)}"
        return "predictive", "no agentic markers found; default to predictive"

    def matched_rubric_lines(self, description: str) -> list[str]:
        text = description.lower()
        return [line["id"] for line in RUBRIC if any(_has_marker(text, kw) for kw in line["keywords"])]


class BedrockModel:
    """Classifies and matches rubric lines with a Bedrock model. Needs AWS credentials; not used in tests."""

    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def _ask_json(self, prompt: str) -> dict:
        try:
            resp = self._client.converse(
                modelId=self._model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 300, "temperature": 0},
            )
            return json.loads(resp["output"]["message"]["content"][0]["text"])
        except Exception as exc:  # any failure is reported as a model error
            raise ModelError(f"bedrock call failed: {type(exc).__name__}") from exc

    def classify(self, description: str) -> tuple[str, str]:
        out = self._ask_json(
            'Classify the AI use case as "predictive", "agentic" or "hybrid". Reply as JSON '
            f'{{"kind": ..., "reason": ...}}.\n\n{description}'
        )
        if out.get("kind") not in ("predictive", "agentic", "hybrid"):
            raise ModelError("model returned an unknown kind")
        return out["kind"], str(out.get("reason", ""))[:200]

    def matched_rubric_lines(self, description: str) -> list[str]:
        ids = [line["id"] for line in RUBRIC]
        out = self._ask_json(
            f"Which rubric lines ({', '.join(ids)}) does this description evidence? "
            f'Reply as JSON {{"matched": [ids]}}.\n\n{description}'
        )
        return [i for i in out.get("matched", []) if i in ids]


def build_model(settings: Settings) -> ScoringModel:
    if settings.model_provider == "bedrock":
        return BedrockModel(settings)
    return OfflineModel()
