# Architecture: use-case portfolio scorer

This diagram shows the components of the scorer and how they relate. The REST API (`app/main.py`) and the MCP server (`app/mcp_server.py`) both call the same agent and tools. The model and store adapters at the bottom are switched by configuration; the Amazon Bedrock, Amazon S3 and PostgreSQL parts are stand-ins that are not exercised by the unit tests.

```mermaid
flowchart LR
  Client["REST client or MCP host"] --> API["app/main.py REST routes"]
  Client --> MCP["app/mcp_server.py FastMCP tools"]
  API --> Agent["app/agent.py PortfolioScorer"]
  MCP --> Agent
  API --> Tools["app/tools.py tools"]
  MCP --> Tools
  Agent --> Tools
  Agent --> Model["app/llm.py ScoringModel"]
  Tools --> Store["app/store.py Store"]
  Tools --> Seed["app/seed.py RUBRIC and demo data"]
  Model --> Offline["OfflineModel, local keyword rules"]
  Model --> Bedrock["BedrockModel, Amazon Bedrock Converse, not used in tests"]
  Tools --> S3["S3Source, Amazon S3, not used in tests"]
  Store --> Postgres["PostgresStore, local stand-in for DynamoDB"]
  Store --> Memory["MemoryStore, tests and demo"]
```
