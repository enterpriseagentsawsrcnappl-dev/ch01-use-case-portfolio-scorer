import time

from app.agent import PortfolioScorer
from app.config import Settings
from app.llm import ModelError, OfflineModel
from app.seed import LABELLED, generate_use_cases
from app.store import MemoryStore
from app.seed import seed
from app.tools import ALL_SCOPES, create_portfolio


def test_classification_agrees_with_labelled_set_for_at_least_80_percent():
    model = OfflineModel()
    hits = sum(model.classify(text)[0] == label for text, label in LABELLED)
    assert hits / len(LABELLED) >= 0.80, f"{hits}/{len(LABELLED)} agreed"


def test_classification_gives_a_reason():
    kind, reason = OfflineModel().classify("Autonomous agent that executes refunds")
    assert kind == "agentic" and "autonomous" in reason


def test_run_completes_and_writes_a_ranking_with_summaries(scorer, store):
    result = scorer.run("WS-STRATEGY", "PF-DEMO")
    assert result.status == "completed"
    assert len(result.ranking["items"]) == 30
    assert store.get("ranking", "PF-DEMO") is not None
    assert len(result.summaries) == 30


def test_every_score_in_the_ranking_cites_a_rubric_line(scorer):
    result = scorer.run("WS-STRATEGY", "PF-DEMO")
    for item in result.ranking["items"]:
        for dimension in ("value", "risk", "readiness"):
            assert item["scores"][dimension]["citations"]


def test_rerun_on_same_input_gives_the_same_ranking(scorer):
    first = scorer.run("WS-STRATEGY", "PF-DEMO").ranking["items"]
    second = scorer.run("WS-STRATEGY", "PF-DEMO").ranking["items"]
    assert first == second


def test_hundred_use_cases_finish_under_ten_minutes(settings):
    store = MemoryStore()
    seed(store)
    create_portfolio(store, "WS-STRATEGY", "Load", generate_use_cases(100), portfolio_id="PF-LOAD")
    started = time.monotonic()
    result = PortfolioScorer(store, OfflineModel(), settings).run("WS-STRATEGY", "PF-LOAD")
    assert result.status == "completed" and len(result.ranking["items"]) == 100
    assert time.monotonic() - started < 600


def test_unknown_workspace_is_denied_before_any_tool_call(scorer):
    result = scorer.run("WS-NOBODY", "PF-DEMO")
    assert result.status == "denied" and result.trace == ["deny:unknown_or_inactive_workspace"]


def test_suspended_workspace_is_denied(scorer):
    assert scorer.run("WS-SUSPENDED", "PF-DEMO").status == "denied"


def test_portfolio_of_another_workspace_is_denied(store, model, settings):
    create_portfolio(store, "WS-SUSPENDED", "Other", generate_use_cases(20), portfolio_id="PF-OTHER")
    result = PortfolioScorer(store, model, settings).run("WS-STRATEGY", "PF-OTHER")
    assert result.status == "denied" and result.trace == ["deny:portfolio_not_in_workspace"]


def test_agent_without_ranking_scope_cannot_write_ranking(store, model, settings):
    read_only = PortfolioScorer(store, model, settings, scopes=frozenset({"portfolio:read"}))
    result = read_only.run("WS-STRATEGY", "PF-DEMO")
    assert result.status == "denied" and "denied:write_ranking" in result.trace
    assert store.get("ranking", "PF-DEMO") is None


def test_unknown_tool_is_denied_by_default(scorer):
    trace = []
    import pytest
    from app.agent import ToolDenied
    with pytest.raises(ToolDenied):
        scorer._check("delete_portfolio", trace)
    assert trace == ["denied:delete_portfolio"]


def test_model_failure_is_reported_as_failed_and_no_ranking_is_written(store, settings):
    class BrokenModel(OfflineModel):
        def classify(self, description):
            raise ModelError("model unavailable")

    result = PortfolioScorer(store, BrokenModel(), settings).run("WS-STRATEGY", "PF-DEMO")
    assert result.status == "failed" and "ModelError" in result.error
    assert store.get("ranking", "PF-DEMO") is None


def test_timeout_is_retried_once(store, settings):
    class FlakyModel(OfflineModel):
        calls = 0

        def classify(self, description):
            FlakyModel.calls += 1
            if FlakyModel.calls == 1:
                raise TimeoutError("slow")
            return super().classify(description)

    assert PortfolioScorer(store, FlakyModel(), settings).run("WS-STRATEGY", "PF-DEMO").status == "completed"


def test_other_errors_are_not_retried(store, settings):
    class BadModel(OfflineModel):
        calls = 0

        def classify(self, description):
            BadModel.calls += 1
            raise ValueError("bad")

    result = PortfolioScorer(store, BadModel(), settings).run("WS-STRATEGY", "PF-DEMO")
    assert result.status == "failed" and BadModel.calls == 1


def test_summaries_mask_personal_data_in_the_description(store, settings):
    create_portfolio(store, "WS-STRATEGY", "Pii", generate_use_cases(19) + [
        {"id": "UC-PII", "name": "PII", "description": "Forecast demand; contact jane.doe@example.com"}],
        portfolio_id="PF-PII")
    result = PortfolioScorer(store, OfflineModel(), settings).run("WS-STRATEGY", "PF-PII")
    assert result.status == "completed"
    assert "jane.doe@example.com" not in result.summaries["UC-PII"]
