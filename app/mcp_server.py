"""MCP server exposing the scorer tools (Model Context Protocol, official Python SDK / FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
The workspace_id is the one the host verified; each tool checks that the portfolio belongs to it.
The MCP tools and the REST routes call the same functions in app/tools.py and app/agent.py.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools as scorer_tools
from app.agent import PortfolioScorer
from app.config import Settings, get_settings
from app.llm import ScoringModel, build_model
from app.seed import RUBRIC
from app.store import Store, build_store

mcp = FastMCP("use-case-portfolio-scorer")
_ctx: dict[str, Any] = {}


def bind(store: Store, model: ScoringModel, settings: Settings) -> None:
    _ctx.update(store=store, model=model, settings=settings)


def _ensure() -> None:
    if "store" not in _ctx:
        settings = get_settings()
        bind(build_store(settings.database_url), build_model(settings), settings)


def _owned_portfolio(workspace_id: str, portfolio_id: str) -> dict[str, Any]:
    _ensure()
    pf = scorer_tools.get_portfolio(_ctx["store"], workspace_id, portfolio_id)
    if pf is None:
        raise ValueError("portfolio not found for this workspace")
    return pf


@mcp.tool(name="rubric.list")
def rubric_list() -> list[dict[str, Any]]:
    """The published scoring rubric: every line has an id that scores cite."""
    return [{"id": line["id"], "dimension": line["dimension"], "text": line["text"]} for line in RUBRIC]


@mcp.tool(name="use_case.classify")
def use_case_classify(workspace_id: str, portfolio_id: str, use_case_id: str) -> dict[str, str]:
    """Classify one use case as predictive, agentic or hybrid, with the reason."""
    _owned_portfolio(workspace_id, portfolio_id)
    uc = scorer_tools.read_use_case(_ctx["store"], portfolio_id, use_case_id)
    if uc is None:
        raise ValueError("use case not found")
    return scorer_tools.classify_use_case(_ctx["model"], uc)


@mcp.tool(name="use_case.score")
def use_case_score(workspace_id: str, portfolio_id: str, use_case_id: str) -> dict[str, Any]:
    """Score value, risk and readiness (1 to 5) for one use case, each with rubric citations."""
    _owned_portfolio(workspace_id, portfolio_id)
    uc = scorer_tools.read_use_case(_ctx["store"], portfolio_id, use_case_id)
    if uc is None:
        raise ValueError("use case not found")
    return scorer_tools.score_criteria(_ctx["model"], uc)


@mcp.tool(name="portfolio.run")
def portfolio_run(workspace_id: str, portfolio_id: str) -> dict[str, Any]:
    """Run the scoring agent on a portfolio and write the ranking. Returns status and trace."""
    _owned_portfolio(workspace_id, portfolio_id)
    result = PortfolioScorer(_ctx["store"], _ctx["model"], _ctx["settings"]).run(workspace_id, portfolio_id)
    return {"status": result.status, "trace": result.trace, "error": result.error}


@mcp.tool(name="ranking.get")
def ranking_get(workspace_id: str, portfolio_id: str) -> dict[str, Any] | None:
    """The stored ranking for a portfolio, or None if no run has completed."""
    _owned_portfolio(workspace_id, portfolio_id)
    return _ctx["store"].get("ranking", portfolio_id)


if __name__ == "__main__":
    mcp.run()
