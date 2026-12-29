import pytest

from app.seed import LABELLED, RUBRIC
from app.store import MemoryStore
from app.llm import OfflineModel
from app.tools import (composite, create_portfolio, get_portfolio, mask_sensitive, parse_upload,
                       score_criteria, write_ranking, one_page_summary, classify_use_case, read_use_case)
from app.seed import labelled_use_cases, generate_use_cases


def test_masking_removes_card_email_and_phone():
    text = mask_sensitive("card 4111 1111 1111 1111, mail jane.doe@example.com, call 555-123-4567")
    assert "4111 1111 1111 1111" not in text and "jane.doe@example.com" not in text and "555-123-4567" not in text
    assert "**** **** **** 1111" in text


def test_csv_and_json_uploads_are_parsed():
    csv_rows = parse_upload("id,name,description\nUC-A,Alpha,Forecast demand\n", "csv")
    json_rows = parse_upload('[{"id": "UC-B", "name": "Beta", "description": "Run a workflow agent"}]', "json")
    assert csv_rows[0]["id"] == "UC-A" and json_rows[0]["description"] == "Run a workflow agent"


def test_upload_rejects_duplicate_ids_bad_format_and_bad_ids():
    with pytest.raises(ValueError):
        parse_upload("id,name,description\nUC-A,a,x\nUC-A,b,y\n", "csv")
    with pytest.raises(ValueError):
        parse_upload("<xml/>", "xml")
    with pytest.raises(ValueError):
        parse_upload('[{"id": "bad id!", "description": "x"}]', "json")


def test_portfolio_holds_20_to_100_use_cases(store):
    with pytest.raises(ValueError):
        create_portfolio(store, "WS-STRATEGY", "small", generate_use_cases(19))
    with pytest.raises(ValueError):
        create_portfolio(store, "WS-STRATEGY", "big", generate_use_cases(101))
    assert create_portfolio(store, "WS-STRATEGY", "ok", generate_use_cases(20))["use_case_count"] == 20


def test_portfolio_of_another_workspace_is_not_visible(store):
    assert get_portfolio(store, "WS-STRATEGY", "PF-DEMO") is not None
    assert get_portfolio(store, "WS-SUSPENDED", "PF-DEMO") is None


def test_every_score_cites_a_rubric_line(store, model):
    for case in store.list("use_case"):
        scores = score_criteria(model, case)
        for dimension in ("value", "risk", "readiness"):
            assert scores[dimension]["citations"], f"{dimension} has no citation for {case['use_case_id']}"
            for c in scores[dimension]["citations"]:
                assert c["rubric_id"] in {line["id"] for line in RUBRIC}


def test_base_line_is_cited_when_no_evidence(store, model):
    case = {"use_case_id": "X", "description": "xylophone quartz"}
    scores = score_criteria(model, case)
    assert [c["rubric_id"] for c in scores["value"]["citations"]] == ["V0"]
    assert scores["value"]["score"] == 1


def test_scores_stay_between_1_and_5(model):
    scores = score_criteria(model, {"use_case_id": "X", "description": "millions revenue cost saving pilot owner platform autonomous credit"})
    assert all(1 <= scores[d]["score"] <= 5 for d in ("value", "risk", "readiness"))


def test_rerun_on_same_input_gives_the_same_ranking(store, model):
    def rank():
        scored = []
        for case in store.list("use_case"):
            cls = classify_use_case(model, case)
            sc = score_criteria(model, case)
            scored.append({"use_case_id": case["use_case_id"], "kind": cls["kind"], "reason": cls["reason"],
                           "scores": {k: sc[k] for k in ("value", "risk", "readiness")}})
        return write_ranking(store, "PF-DEMO", scored, model.name)["items"]
    assert [i["use_case_id"] for i in rank()] == [i["use_case_id"] for i in rank()]


def test_composite_uses_value_risk_and_readiness():
    scores = {"value": {"score": 5}, "risk": {"score": 1}, "readiness": {"score": 5}}
    assert composite(scores) == round(0.5 * 5 + 0.3 * 5 + 0.2 * 5, 2)


def test_summary_is_masked_and_lists_citations(store, model):
    case = {"use_case_id": "UC-9", "name": "Nine", "description": "Contact jane@example.com about the refund"}
    cls = classify_use_case(model, case)
    text = one_page_summary(case, cls, {k: score_criteria(model, case)[k] for k in ("value", "risk", "readiness")})
    assert "jane@example.com" not in text and "[email masked]" in text
    assert "[R2]" in text  # "refund" evidences a customer-facing decision
