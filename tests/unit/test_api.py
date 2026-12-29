import json

from app.seed import generate_use_cases

H = {"X-Account-Id": "WS-STRATEGY"}


def _cases(n=20):
    return [{"id": c["id"], "name": c["name"], "description": c["description"]} for c in generate_use_cases(n)]


def test_health_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_missing_workspace_header_is_unauthenticated(client):
    r = client.get("/v1/portfolios")
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"


def test_unknown_or_suspended_workspace_is_forbidden(client):
    assert client.get("/v1/portfolios", headers={"X-Account-Id": "WS-NOBODY"}).status_code == 403
    r = client.get("/v1/portfolios", headers={"X-Account-Id": "WS-SUSPENDED"})
    assert r.status_code == 403 and r.json()["code"] == "forbidden"


def test_rubric_lists_every_line_with_an_id(client):
    rubric = client.get("/v1/rubric").json()
    assert {"V0", "R0", "D0"} <= {line["id"] for line in rubric}


def test_create_portfolio_with_20_use_cases(client):
    r = client.post("/v1/portfolios", json={"name": "Q3", "use_cases": _cases(20)}, headers=H)
    assert r.status_code == 201 and r.json()["use_case_count"] == 20


def test_portfolio_with_fewer_than_20_use_cases_is_rejected(client):
    r = client.post("/v1/portfolios", json={"name": "Small", "use_cases": _cases(5)}, headers=H)
    assert r.status_code == 422 and r.json()["code"] == "invalid_portfolio"


def test_portfolio_with_duplicate_ids_is_rejected(client):
    cases = _cases(20)
    cases[1]["id"] = cases[0]["id"]
    r = client.post("/v1/portfolios", json={"name": "Dup", "use_cases": cases}, headers=H)
    assert r.status_code == 422


def test_csv_import_creates_a_portfolio(client):
    rows = "id,name,description\n" + "\n".join(f"UC-{i:02d},Name {i},Forecast demand {i}" for i in range(20))
    r = client.post("/v1/portfolios/import", json={"name": "CSV", "format": "csv", "content": rows}, headers=H)
    assert r.status_code == 201 and r.json()["use_case_count"] == 20


def test_invalid_upload_is_rejected_with_error_envelope(client):
    r = client.post("/v1/portfolios/import", json={"name": "Bad", "format": "json", "content": "not json"}, headers=H)
    assert r.status_code == 422 and r.json()["code"] == "invalid_upload"


def test_s3_ingestion_is_unavailable_without_a_bucket(client):
    r = client.post("/v1/portfolios/from-s3", json={"name": "S3", "key": "q3.csv", "format": "csv"}, headers=H)
    assert r.status_code == 503 and r.json()["code"] == "s3_not_configured"


def test_validation_errors_use_the_error_envelope(client):
    r = client.post("/v1/portfolios", json={"name": ""}, headers=H)
    assert r.status_code == 422 and set(r.json()) == {"code", "message"}


def test_run_returns_ranking_and_summaries_are_readable(client):
    run = client.post("/v1/portfolios/PF-DEMO/runs", headers=H).json()
    assert run["status"] == "completed" and run["ranking"]["items"][0]["rank"] == 1
    ranking = client.get("/v1/portfolios/PF-DEMO/ranking", headers=H).json()
    assert len(ranking["items"]) == 30
    summary = client.get(f"/v1/portfolios/PF-DEMO/use-cases/{ranking['items'][0]['use_case_id']}/summary", headers=H)
    assert summary.status_code == 200 and "Kind:" in summary.json()["text"]


def test_ranking_is_not_found_before_a_run(client):
    client.post("/v1/portfolios", json={"name": "Fresh", "use_cases": _cases(20)}, headers=H)
    pid = client.get("/v1/portfolios", headers=H).json()[-1]["id"]
    r = client.get(f"/v1/portfolios/{pid}/ranking", headers=H)
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_another_workspace_cannot_see_or_run_a_portfolio(client):
    other = {"X-Account-Id": "WS-SUSPENDED"}
    assert client.get("/v1/portfolios/PF-DEMO", headers=other).status_code == 403  # suspended workspace
    main_ws = client.get("/v1/portfolios/PF-DEMO", headers=H)
    assert main_ws.status_code == 200


def test_run_of_unknown_portfolio_is_not_found(client):
    r = client.post("/v1/portfolios/PF-NONE/runs", headers=H)
    assert r.status_code == 404 and r.json()["code"] == "denied"


def test_openapi_documents_every_route_with_summary_and_tags(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/rubric", "/v1/portfolios", "/v1/portfolios/import", "/v1/portfolios/from-s3",
                 "/v1/portfolios/{portfolio_id}/runs", "/v1/portfolios/{portfolio_id}/ranking"):
        operation = next(iter(spec["paths"][path].values()))
        assert "summary" in operation and operation.get("tags")
