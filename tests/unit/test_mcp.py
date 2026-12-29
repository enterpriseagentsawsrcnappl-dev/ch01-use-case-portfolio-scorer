import asyncio

import pytest

from app import mcp_server


def _call(name, args):
    return asyncio.run(mcp_server.mcp.call_tool(name, args))


def test_mcp_server_exposes_the_scorer_tools():
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"rubric.list", "use_case.classify", "use_case.score", "portfolio.run", "ranking.get"}


def test_mcp_run_uses_the_bound_store_and_returns_completed(store, model, settings):
    mcp_server.bind(store, model, settings)
    result = str(_call("portfolio.run", {"workspace_id": "WS-STRATEGY", "portfolio_id": "PF-DEMO"}))
    assert "completed" in result


def test_mcp_refuses_a_portfolio_of_another_workspace(store, model, settings):
    mcp_server.bind(store, model, settings)
    with pytest.raises(Exception):
        _call("ranking.get", {"workspace_id": "WS-SUSPENDED", "portfolio_id": "PF-DEMO"})
