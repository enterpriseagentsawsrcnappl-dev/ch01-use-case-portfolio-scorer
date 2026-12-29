# Agentic flow: the scoring agent loop

This state diagram shows the states of `PortfolioScorer.run` in `app/agent.py`, taken from the code. The agent checks the workspace and portfolio, then loops over each use case through read, classify and score, and writes the ranking once at the end. A denied tool call or any other error ends the run without writing a ranking.

```mermaid
stateDiagram-v2
  [*] --> CheckWorkspace
  CheckWorkspace --> Denied: unknown or inactive workspace
  CheckWorkspace --> CheckPortfolio: workspace active
  CheckPortfolio --> Denied: portfolio not in workspace
  CheckPortfolio --> ListUseCases: portfolio found
  ListUseCases --> ReadUseCase: list_use_cases granted
  ReadUseCase --> ClassifyUseCase: read_use_case granted
  ClassifyUseCase --> ScoreCriteria: classify_use_case granted
  ScoreCriteria --> Summarize: score_criteria granted
  Summarize --> ReadUseCase: next use case
  Summarize --> WriteRanking: no use cases left
  WriteRanking --> Completed: write_ranking granted, ranking and summaries stored
  ListUseCases --> Denied: scope missing
  ReadUseCase --> Denied: scope missing
  ClassifyUseCase --> Denied: scope missing
  ScoreCriteria --> Denied: scope missing
  WriteRanking --> Denied: scope missing
  ReadUseCase --> Failed: other error
  ClassifyUseCase --> Failed: error after retry
  ScoreCriteria --> Failed: error after retry
  WriteRanking --> Failed: other error
  Completed --> [*]
  Denied --> [*]
  Failed --> [*]
```
