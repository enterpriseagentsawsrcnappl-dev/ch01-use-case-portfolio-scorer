"""HTTP API for the portfolio scorer. Swagger UI at /docs, OpenAPI at /openapi.json.

The workspace comes from the X-Account-Id header set by the gateway, never from the body.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools as scorer_tools
from app.agent import PortfolioScorer
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import RUBRIC, seed
from app.store import Store, build_store

app = FastAPI(
    title="AI Use-Case Portfolio Scorer (ch01)",
    version="0.1.0",
    description="Classifies AI use cases as predictive, agentic or hybrid, scores value, risk and readiness "
                "on a published rubric, and ranks the portfolio. PRD: PRD-CH01-USE-CASE-PORTFOLIO-SCORER.",
)


class ErrorOut(BaseModel):
    code: str
    message: str


class UseCaseIn(BaseModel):
    id: str = Field(min_length=1, max_length=40, examples=["UC-NEW-01"])
    name: str = Field(default="", max_length=120)
    description: str = Field(min_length=1, max_length=2000, examples=["Forecast card spend per segment"])


class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, examples=["Q3 candidate list"])
    use_cases: list[UseCaseIn] = Field(description="20 to 100 synthetic use cases.")


class ImportIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    format: Literal["csv", "json"]
    content: str = Field(min_length=1, max_length=500_000, description="CSV with id,name,description or a JSON list.")


class FromS3In(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    key: str = Field(min_length=1, max_length=300, examples=["portfolios/q3.csv"])
    format: Literal["csv", "json"]


class PortfolioOut(BaseModel):
    id: str
    name: str
    use_case_count: int


class RubricLineOut(BaseModel):
    id: str
    dimension: str
    text: str


class RankingItemOut(BaseModel):
    use_case_id: str
    rank: int
    composite: float
    kind: str
    reason: str
    scores: dict[str, Any] = Field(description="value, risk and readiness, each with cited rubric lines.")


class RankingOut(BaseModel):
    id: str
    items: list[RankingItemOut]
    model_version: str
    input_digest: str


class RunOut(BaseModel):
    status: str = Field(description="completed, denied or failed")
    portfolio_id: str
    trace: list[str] = Field(description="Ordered tool calls (no use-case text).")
    error: str | None = None
    ranking: RankingOut | None = None


class SummaryOut(BaseModel):
    use_case_id: str
    text: str = Field(description="One-page summary, masked.")


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_settings_dep() -> Settings:
    return _state["settings"]


def get_workspace_id(request: Request) -> str:
    """Verified workspace from the gateway header. Unknown or inactive workspaces are denied."""
    workspace_id = request.headers.get("X-Account-Id")
    if not workspace_id:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "X-Account-Id header is required"})
    if scorer_tools.get_workspace(get_store(), workspace_id) is None:
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "workspace is not allowed"})
    return workspace_id


@app.on_event("startup")
def startup() -> None:
    settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    model = build_model(settings)
    _state.update(store=store, settings=settings, model=model)
    mcp_server.bind(store, model, settings)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=detail)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"code": "validation_error", "message": "request body is invalid"})


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.get("/v1/rubric", response_model=list[RubricLineOut], tags=["rubric"], summary="The published scoring rubric")
def rubric() -> list[RubricLineOut]:
    return [RubricLineOut(id=line["id"], dimension=line["dimension"], text=line["text"]) for line in RUBRIC]


def _create(name: str, use_cases: list[dict[str, str]], workspace_id: str) -> PortfolioOut:
    settings = get_settings()
    try:
        pf = scorer_tools.create_portfolio(get_store(), workspace_id, name, use_cases,
                                           min_count=settings.min_use_cases, max_count=settings.max_use_cases)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_portfolio", "message": str(exc)})
    return PortfolioOut(id=pf["id"], name=pf["name"], use_case_count=pf["use_case_count"])


@app.post("/v1/portfolios", response_model=PortfolioOut, status_code=201, tags=["portfolios"],
          summary="Create a portfolio from use cases in the request body",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def create_portfolio(body: PortfolioCreate, workspace_id: str = Depends(get_workspace_id)) -> PortfolioOut:
    cases = [{"id": u.id, "name": u.name or u.id, "description": u.description} for u in body.use_cases]
    if len({c["id"] for c in cases}) != len(cases):
        raise HTTPException(status_code=422, detail={"code": "invalid_portfolio", "message": "use case ids must be unique"})
    return _create(body.name, cases, workspace_id)


@app.post("/v1/portfolios/import", response_model=PortfolioOut, status_code=201, tags=["portfolios"],
          summary="Import a CSV or JSON file of use cases (ingestion)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def import_portfolio(body: ImportIn, workspace_id: str = Depends(get_workspace_id)) -> PortfolioOut:
    try:
        cases = scorer_tools.parse_upload(body.content, body.format)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_upload", "message": str(exc)})
    return _create(body.name, cases, workspace_id)


@app.post("/v1/portfolios/from-s3", response_model=PortfolioOut, status_code=201, tags=["portfolios"],
          summary="Ingest a CSV or JSON file from Amazon S3 (503 when S3 is not configured)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}, 503: {"model": ErrorOut}})
def import_from_s3(body: FromS3In, workspace_id: str = Depends(get_workspace_id),
                   settings: Settings = Depends(get_settings_dep)) -> PortfolioOut:
    if not settings.s3_bucket:
        raise HTTPException(status_code=503, detail={"code": "s3_not_configured", "message": "PORTFOLIO_S3_BUCKET is not set"})
    source = scorer_tools.S3Source(settings.s3_bucket)
    try:
        cases = scorer_tools.parse_upload(source.read(body.key), body.format)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_upload", "message": str(exc)})
    return _create(body.name, cases, workspace_id)


@app.get("/v1/portfolios", response_model=list[PortfolioOut], tags=["portfolios"],
         summary="List portfolios of the verified workspace", responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def list_portfolios(workspace_id: str = Depends(get_workspace_id)) -> list[PortfolioOut]:
    return [PortfolioOut(id=p["id"], name=p["name"], use_case_count=p["use_case_count"])
            for p in get_store().list("portfolio") if p["workspace_id"] == workspace_id]


@app.get("/v1/portfolios/{portfolio_id}", response_model=PortfolioOut, tags=["portfolios"],
         summary="Get one portfolio of the verified workspace",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def get_portfolio(portfolio_id: str, workspace_id: str = Depends(get_workspace_id)) -> PortfolioOut:
    pf = scorer_tools.get_portfolio(get_store(), workspace_id, portfolio_id)
    if pf is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "portfolio not found"})
    return PortfolioOut(id=pf["id"], name=pf["name"], use_case_count=pf["use_case_count"])


@app.post("/v1/portfolios/{portfolio_id}/runs", response_model=RunOut, tags=["runs"],
          summary="Run the scoring agent and write the ranking",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}, 500: {"model": ErrorOut}})
def start_run(portfolio_id: str, workspace_id: str = Depends(get_workspace_id)) -> RunOut:
    result = PortfolioScorer(get_store(), _state["model"], get_settings()).run(workspace_id, portfolio_id)
    if result.status == "denied":
        code = 404 if result.error == "portfolio not found" else 403
        raise HTTPException(status_code=code, detail={"code": "denied", "message": result.error or "denied"})
    if result.status == "failed":
        raise HTTPException(status_code=500, detail={"code": "run_failed", "message": result.error or "run failed"})
    ranking = get_store().get("ranking", portfolio_id)
    return RunOut(status=result.status, portfolio_id=portfolio_id, trace=result.trace, error=None,
                  ranking=RankingOut(**ranking) if ranking else None)


@app.get("/v1/portfolios/{portfolio_id}/ranking", response_model=RankingOut, tags=["runs"],
         summary="The stored ranking for a portfolio",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def get_ranking(portfolio_id: str, workspace_id: str = Depends(get_workspace_id)) -> RankingOut:
    if scorer_tools.get_portfolio(get_store(), workspace_id, portfolio_id) is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "portfolio not found"})
    ranking = get_store().get("ranking", portfolio_id)
    if ranking is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no ranking yet; run the portfolio first"})
    return RankingOut(**ranking)


@app.get("/v1/portfolios/{portfolio_id}/use-cases/{use_case_id}/summary", response_model=SummaryOut, tags=["runs"],
         summary="One-page summary for a scored use case",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def get_summary(portfolio_id: str, use_case_id: str, workspace_id: str = Depends(get_workspace_id)) -> SummaryOut:
    if scorer_tools.get_portfolio(get_store(), workspace_id, portfolio_id) is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "portfolio not found"})
    record = get_store().get("summary", f"{portfolio_id}:{use_case_id}")
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no summary yet; run the portfolio first"})
    return SummaryOut(use_case_id=use_case_id, text=record["text"])
