# AI Use-Case Portfolio Scorer (ch01)

A small scoring agent for retail-banking strategy. It classifies candidate AI use cases as
predictive, agentic or hybrid, scores each on value, risk and readiness against a published rubric,
and ranks the portfolio. Every score cites the rubric lines it rests on.

All data is synthetic. The offline model is deterministic, so the default run needs no AWS credentials.

## Architecture and flow diagrams

Full diagrams, each with a short description, are in `docs/`: [architecture](docs/architecture.md), [request flow](docs/request-flow.md), [agentic flow](docs/agentic-flow.md), [MCP and agent invocations](docs/mcp-agent-invocations.md).

```mermaid
flowchart LR
  API["REST API app/main.py"] --> Agent["PortfolioScorer app/agent.py"]
  MCP["MCP server app/mcp_server.py"] --> Agent
  Agent --> Tools["app/tools.py"]
  Tools --> Store["app/store.py Store"]
  Agent --> Model["app/llm.py ScoringModel"]
```

```mermaid
sequenceDiagram
  participant C as Client
  participant API as app/main.py
  participant A as PortfolioScorer
  C->>API: POST /v1/portfolios/{id}/runs with X-Account-Id
  API->>A: run(workspace, portfolio)
  A-->>API: RunResult with trace and ranking
  API-->>C: RunOut
```

```mermaid
stateDiagram-v2
  [*] --> Checks
  Checks --> ScoreEachUseCase: workspace and portfolio ok
  ScoreEachUseCase --> ScoreEachUseCase: next use case
  ScoreEachUseCase --> WriteRanking: none left
  WriteRanking --> Completed
  Checks --> Denied
  ScoreEachUseCase --> Failed
  Completed --> [*]
  Denied --> [*]
  Failed --> [*]
```

```mermaid
sequenceDiagram
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant A as PortfolioScorer
  H->>MCP: portfolio.run(workspace_id, portfolio_id)
  MCP->>A: run, each tool checked against TOOL_PERMISSIONS
  A-->>MCP: status and trace
  MCP-->>H: result
```

## Architecture

```
POST /v1/portfolios/import  (CSV or JSON, 20 to 100 use cases)   POST /v1/portfolios/from-s3 (S3 adapter)
                    \                                             /
                     v                                           v
                 tools.py  parse_upload, create_portfolio  ->  store (portfolio, use_case)
                                                                  |
POST /v1/portfolios/{id}/runs                                     v
   -> agent.py PortfolioScorer (plain function-calling loop, no workflow gate, so no LangGraph)
        list_use_cases -> per use case: read_use_case, classify_use_case, score_criteria
        -> write_ranking (idempotent) + one-page summary per use case
   every tool call is checked against the scopes the run holds (deny by default)
   llm.py: OfflineModel (keyword rules over the rubric) or BedrockModel (Converse, not used in tests)
```

- `app/seed.py`: the published rubric (V/R/D lines, each with a base line), a labelled set of 30
  synthetic use cases, and a demo workspace.
- `app/tools.py`: plain Python tools; `TOOL_PERMISSIONS` states the permission each one needs.
- `app/agent.py`: the scoring loop and the `RunResult` (`completed`, `denied` or `failed`).
- `app/mcp_server.py`: the same tools over MCP.
- `app/main.py`: the REST API. The workspace comes from the `X-Account-Id` header, never the body.

Scoring: each dimension is `min(5, 1 + 2 * matched rubric lines)`, or the base line (score 1) when
nothing matches. Composite = 0.5 value + 0.3 (6 - risk) + 0.2 readiness. Ties break on use-case id.

## Endpoints

Swagger UI: `http://localhost:19001/docs`. OpenAPI: `/openapi.json`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live`, `/health/ready` | Health probes |
| GET | `/v1/rubric` | The published rubric |
| POST | `/v1/portfolios` | Create a portfolio from JSON use cases (20 to 100) |
| POST | `/v1/portfolios/import` | Ingest CSV or JSON text |
| POST | `/v1/portfolios/from-s3` | Ingest from S3 (503 unless `PORTFOLIO_S3_BUCKET` is set) |
| GET | `/v1/portfolios`, `/v1/portfolios/{id}` | List and read portfolios of the workspace |
| POST | `/v1/portfolios/{id}/runs` | Run the scoring agent and write the ranking |
| GET | `/v1/portfolios/{id}/ranking` | The stored ranking with scores and citations |
| GET | `/v1/portfolios/{id}/use-cases/{uc}/summary` | One-page summary for a use case |

Errors use `{"code", "message"}`. Unknown workspace: 403. Another workspace's portfolio: 404.

## MCP tools

Served by `python -m app.mcp_server` (FastMCP over stdio):

- `rubric.list`
- `use_case.classify(workspace_id, portfolio_id, use_case_id)`
- `use_case.score(workspace_id, portfolio_id, use_case_id)`
- `portfolio.run(workspace_id, portfolio_id)`
- `ranking.get(workspace_id, portfolio_id)`

## Run with Docker Compose

```
docker compose up --build
curl -s -X POST -H "X-Account-Id: WS-STRATEGY" http://localhost:19001/v1/portfolios/PF-DEMO/runs
curl -s -H "X-Account-Id: WS-STRATEGY" http://localhost:19001/v1/portfolios/PF-DEMO/ranking
docker compose down
```

Ports: API `19001`, PostgreSQL (pgvector) `25001`. The demo password in `docker-compose.yml` is local only.

## Tests

```
python -m pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **45 passed**. Coverage of `app/`: **85%** in total; **87%** with `app/store.py` (the
PostgresStore branch) left out, as CONVENTIONS allow. The AWS adapter classes (`BedrockModel`, `S3Source`)
are counted in these numbers, so the figure is conservative.

Acceptance criteria turned into tests:

- Classification agrees with a labelled set for at least 80%: `test_classification_agrees_with_labelled_set_for_at_least_80_percent`.
  Measured 30 of 30. **Caveat:** the labelled set was written with these keyword rules in mind, so this
  is a regression check, not an independent validation.
- Every score cites a rubric line: `test_every_score_in_the_ranking_cites_a_rubric_line`, `test_every_score_cites_a_rubric_line`.
- A re-run gives the same ranking: `test_rerun_on_same_input_gives_the_same_ranking`.
- 100 use cases finish in under 10 minutes: `test_hundred_use_cases_finish_under_ten_minutes` (offline; the test asserts under 600 seconds, the measured time was not recorded).

Safety rules as tests: deny by default for unknown and suspended workspaces, cross-workspace portfolios,
a tool outside the granted scopes (`test_unknown_tool_is_denied_by_default`), a run without
`ranking:write` (`test_agent_without_ranking_scope_cannot_write_ranking`), a failed model that must
not produce a ranking (`test_model_failure_is_reported_as_failed_and_no_ranking_is_written`), bounded
retry for timeouts only, and masking of emails and card numbers in summaries.

## Verified with Docker Compose

Run on this machine: `/health/live` returned `{"status":"ok"}`, `/health/ready` returned
`{"status":"ok","model":"offline","store":"postgres"}`, `POST .../PF-DEMO/runs` returned `completed`
with a 30-item ranking, the ranking endpoint returned 30 items, and a call without the header returned
`401 unauthenticated`.

## Not exercised

- Amazon Bedrock (`BedrockModel`, Converse): code only, never called in tests or in the compose check.
- Amazon S3 (`S3Source`, `from-s3` route): the route returns 503 in tests; the S3 read is not run.
- AWS Lambda, Amazon DynamoDB, Amazon CloudWatch: not used. PostgreSQL stands in for DynamoDB; logs go to stdout.
- Infrastructure as code, dashboards and the AWS-account acceptance runs are not part of this project.
- Acceptance criteria that need the AWS account or a real strategy team's labels.
- Production readiness is not claimed.
