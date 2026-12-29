"""Portfolio scoring agent, run as a plain function-calling loop (no workflow gate, so no LangGraph).

Plan: list the use cases; for each one read -> classify -> score; then write the ranking once.
Every tool call is checked against the scopes this run was granted. A denied call ends the run as
"denied"; any other failure ends it as "failed". In both cases no ranking is written, so a failure is
never reported as success. The workspace comes from the caller's verified header, never from the model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.llm import ScoringModel
from app.store import Store
from app.tools import (ALL_SCOPES, TOOL_PERMISSIONS, classify_use_case, get_portfolio, get_workspace,
                       list_use_cases, one_page_summary, read_use_case, score_criteria, write_ranking)


@dataclass
class RunResult:
    status: str                     # "completed", "denied" or "failed"
    portfolio_id: str
    trace: list[str] = field(default_factory=list)
    ranking: dict[str, Any] | None = None
    summaries: dict[str, str] = field(default_factory=dict)
    error: str | None = None


class ToolDenied(Exception):
    pass


class PortfolioScorer:
    def __init__(self, store: Store, model: ScoringModel, settings: Settings, scopes: frozenset[str] = ALL_SCOPES) -> None:
        self._store = store
        self._model = model
        self._settings = settings
        self._scopes = frozenset(scopes)

    def _check(self, tool: str, trace: list[str]) -> None:
        permission = TOOL_PERMISSIONS.get(tool)
        if permission is None or permission not in self._scopes:
            trace.append(f"denied:{tool}")
            raise ToolDenied(tool)
        trace.append(f"tool:{tool}")

    @staticmethod
    def _with_retry(fn: Any, *args: Any) -> Any:
        """Bounded retry (two attempts) for timeouts only. Other errors are not retried."""
        for attempt in range(2):
            try:
                return fn(*args)
            except TimeoutError:
                if attempt == 1:
                    raise
        raise AssertionError("unreachable")

    def run(self, workspace_id: str, portfolio_id: str) -> RunResult:
        trace: list[str] = []
        if get_workspace(self._store, workspace_id) is None:
            return RunResult("denied", portfolio_id, ["deny:unknown_or_inactive_workspace"], error="workspace not allowed")
        if get_portfolio(self._store, workspace_id, portfolio_id) is None:
            return RunResult("denied", portfolio_id, ["deny:portfolio_not_in_workspace"], error="portfolio not found")

        scored: list[dict[str, Any]] = []
        summaries: dict[str, str] = {}
        try:
            self._check("list_use_cases", trace)
            for case in list_use_cases(self._store, portfolio_id):
                self._check("read_use_case", trace)
                use_case = read_use_case(self._store, portfolio_id, case["use_case_id"])
                if use_case is None:
                    raise LookupError("use case disappeared during the run")
                self._check("classify_use_case", trace)
                classification = self._with_retry(classify_use_case, self._model, use_case)
                self._check("score_criteria", trace)
                scores = self._with_retry(score_criteria, self._model, use_case)
                score_block = {k: scores[k] for k in ("value", "risk", "readiness")}
                scored.append({"use_case_id": use_case["use_case_id"], "kind": classification["kind"],
                               "reason": classification["reason"], "scores": score_block})
                summaries[use_case["use_case_id"]] = one_page_summary(use_case, classification, score_block)
            self._check("write_ranking", trace)
            ranking = write_ranking(self._store, portfolio_id, scored, self._model.name)
            for use_case_id, text in summaries.items():
                self._store.put("summary", {"id": f"{portfolio_id}:{use_case_id}", "text": text})
        except ToolDenied as exc:
            return RunResult("denied", portfolio_id, trace, error=f"tool not granted: {exc}")
        except Exception as exc:  # reported as failed; the message carries no use-case text
            trace.append("failed")
            return RunResult("failed", portfolio_id, trace, error=f"{type(exc).__name__}: {str(exc)[:160]}")
        return RunResult("completed", portfolio_id, trace, ranking=ranking, summaries=summaries)
