# MCP and agent tool invocations

This sequence shows how an MCP host reaches the scorer tools in `app/mcp_server.py` and how the agent checks each tool against `TOOL_PERMISSIONS` in `app/tools.py` before calling it. The `portfolio.run` tool passes the verified workspace to the agent, which runs the scope check on every step. The `use_case.classify` and `use_case.score` tools check workspace ownership of the portfolio but do not go through the agent's scope check.

```mermaid
sequenceDiagram
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant T as app/tools.py
  participant A as app/agent.py PortfolioScorer
  participant S as app/store.py Store
  H->>MCP: portfolio.run(workspace_id, portfolio_id)
  MCP->>T: get_portfolio(workspace_id, portfolio_id) ownership check
  alt portfolio not owned by workspace
    MCP-->>H: error portfolio not found for this workspace
  else owned
    MCP->>A: run(workspace_id, portfolio_id)
    loop each tool the agent calls
      A->>A: _check(tool) against TOOL_PERMISSIONS
      alt permission missing or tool unknown
        A-->>MCP: denied, trace has denied tool
      else permission granted
        A->>T: call tool, for example read_use_case or write_ranking
        T->>S: read or write record
        T-->>A: result
      end
    end
    A-->>MCP: RunResult status, trace, error
    MCP-->>H: status, trace, error
  end
  H->>MCP: use_case.score(workspace_id, portfolio_id, use_case_id)
  MCP->>T: get_portfolio ownership check, then score_criteria
  MCP-->>H: value, risk and readiness with rubric citations
```
