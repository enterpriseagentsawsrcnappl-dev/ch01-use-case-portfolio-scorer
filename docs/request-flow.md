# Request flow: starting a scoring run

This sequence follows one `POST /v1/portfolios/{id}/runs` request from the gateway header check through the scoring agent to the stored ranking and the response. The workspace comes from the `X-Account-Id` header and is checked before the agent runs. The response carries the ordered tool trace and the ranking that the run wrote.

```mermaid
sequenceDiagram
  participant C as Client
  participant API as app/main.py
  participant T as app/tools.py
  participant A as app/agent.py PortfolioScorer
  participant M as app/llm.py model
  participant S as app/store.py Store
  C->>API: POST /v1/portfolios/PF-DEMO/runs with X-Account-Id
  API->>T: get_workspace(workspace_id)
  T->>S: get(workspace)
  S-->>T: workspace record
  alt unknown or inactive workspace
    API-->>C: 403 forbidden
  else active workspace
    API->>A: run(workspace_id, portfolio_id)
    A->>T: get_portfolio(workspace_id, portfolio_id)
    alt portfolio not in workspace
      A-->>API: denied
      API-->>C: 404 denied
    else portfolio found
      loop each use case
        A->>T: list_use_cases, read_use_case
        A->>T: classify_use_case(model, use_case)
        T->>M: classify
        A->>T: score_criteria(model, use_case)
        T->>M: score with rubric citations
      end
      A->>T: write_ranking(scored, model name)
      T->>S: put ranking
      A->>S: put summary per use case
      A-->>API: RunResult completed with trace
      API->>S: get ranking
      API-->>C: 200 RunOut with status, trace and ranking
    end
  end
```
