"""The eval checks do not call a model."""

from pathlib import Path

import yaml

from evals.checks import check_turn, contains_number

QUESTIONS = Path(__file__).resolve().parents[2] / "evals" / "questions.yaml"


def test_compose_database_host_becomes_localhost() -> None:
    from evals.run_evals import _localhost_url

    rewritten = _localhost_url("postgresql://copilot:copilot@db:5432/copilot", 5433)
    assert rewritten == "postgresql://copilot:copilot@localhost:5433/copilot"
    same = "postgresql://copilot:copilot@localhost:5432/copilot"
    assert _localhost_url(same, 5433) == same


def test_question_file_has_ten_cases() -> None:
    cases = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    assert len(cases) == 10
    assert len({case["id"] for case in cases}) == 10
    assert cases[3]["id"] == "lowest_cpa"
    assert len(cases[3]["turns"]) == 2


def test_comma_and_plain_numbers_match() -> None:
    assert contains_number("spend was 85,000", 85000)
    assert contains_number("spend was 85000", 85000)
    assert not contains_number("spend was 85", 85000)


def test_tools_must_match_exactly() -> None:
    reasons = check_turn(
        {"expected_tools": []},
        answer="Hello",
        tools_used=["query_ad_data"],
        citations=[],
    )
    assert reasons == ["tools ['query_ad_data'] != []"]


def test_citation_page_and_abstain() -> None:
    citations = [
        {"document_name": "Brand_Guide.pdf", "page_start": 3, "page_end": 3},
    ]
    assert check_turn(
        {"must_cite": {"document": "Brand_Guide.pdf", "page": 3}},
        answer="Ink is #1B3A4B.",
        tools_used=["search_documents"],
        citations=citations,
    ) == []
    missed = check_turn(
        {"must_cite": {"document": "Brand_Guide.pdf", "page": 3}},
        answer="See the guide.",
        tools_used=[],
        citations=[{"document_name": "Brand_Guide.pdf", "page_start": 1, "page_end": 1}],
    )
    assert missed == ["no citation for Brand_Guide.pdf covering page 3"]
    silent = check_turn(
        {"must_abstain": True},
        answer="The guide doesn't mention discounts.",
        tools_used=["search_documents"],
        citations=[],
    )
    assert silent == []
    cited = check_turn(
        {"must_abstain": True},
        answer="The guide doesn't mention discounts.",
        tools_used=["search_documents"],
        citations=citations,
    )
    assert cited == ["abstain answer still has citations"]


def test_golden_rows_and_unavailable() -> None:
    reasons = check_turn(
        {"sql_golden": {"match": ["ad_id", "roas"]}},
        answer="AD-0007 returned 2.50.",
        tools_used=["query_ad_data"],
        citations=[],
        rows=[{"ad_id": "AD-0007", "roas": 2.5}, {"ad_id": "AD-0008", "roas": 1.2}],
    )
    assert reasons == ["missing ad_id AD-0008", "missing roas 1.2"]
    unavailable = check_turn(
        {"must_be_unavailable": True, "must_mention_all": ["AD-0021"]},
        answer="AD-0021 has zero purchases, so cost per purchase is not available.",
        tools_used=["query_ad_data"],
        citations=[],
    )
    assert unavailable == []
    infinite = check_turn(
        {"must_be_unavailable": True},
        answer="AD-0021 cost per purchase is infinity.",
        tools_used=["query_ad_data"],
        citations=[],
    )
    assert infinite == ["answer says infinity"]
