"""Contract tests for convertible_alert clause-event facts and input validation."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from convertible_alert.domain.engine import CaseValidationError, build_draft, canonical_digest
from convertible_alert.iface.cli import app
from convertible_alert.iface.web import app as web_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "convertible-alert-case.json"
runner = CliRunner()
client = TestClient(web_app)


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def test_sample_is_synthetic_and_complete() -> None:
    case = sample()
    assert case["case_id"] == "convertible-alert-synthetic-001"
    assert case["facts"]["synthetic"] is True
    assert len(case["facts"]["clauses"]) == 4
    assert len(case["sources"]) == 2
    assert case["user_focus"] == ["下修触发", "待补条款", "触发风险"]


def test_draft_has_events_issues_and_focus() -> None:
    draft = build_draft(sample())
    hard = draft["hard_facts"]
    assert draft["status"] == "facts_ready"
    assert draft["artifact_kind"] == "条款事件预警单"
    assert hard["issue_count"] == 5
    assert hard["mapping_issue_count"] == 2
    assert hard["gap_issue_count"] == 1
    assert hard["risk_issue_count"] == 2
    assert hard["user_focus"] == ["revision", "gap", "verification"]
    assert hard["focus_points"][0]["label"] == "下修触发"
    assert len(draft["input_sha256"]) == 64


def test_trigger_statuses_are_deterministic() -> None:
    hard = build_draft(sample())["hard_facts"]
    status = {event["event_id"]: event["status"] for event in hard["events"]}
    assert status == {
        "EV_FORCED": "not_triggered",
        "EV_REVISION": "triggered",
        "EV_PUTBACK": "watch",
        "EV_MATURITY": "watch",
    }
    revision = next(event for event in hard["events"] if event["event_id"] == "EV_REVISION")
    assert revision["observed_days"] == 21
    assert revision["required_days"] == 15
    assert "71.0%" in revision["display"]


def test_gap_and_risk_candidates_are_bound_to_clauses() -> None:
    hard = build_draft(sample())["hard_facts"]
    issues = {issue["issue_id"]: issue for issue in hard["issues"]}
    gap = issues["GAP_MATURITY"]
    assert gap["kind"] == "gap"
    assert gap["clause_pool"] == []
    assert gap["available_generic_clause_ids"] == ["C5"]
    assert "settlement" in gap["missing_elements"]
    assert gap["missing_element_labels"] == ["到期日", "到期兑付安排", "摘牌与存续安排"]
    risk = issues["RISK_REVISION_BOARD"]
    assert risk["kind"] == "risk"
    assert risk["clause_id"] == "C2"
    assert risk["missing_elements"] == ["board_resolution"]
    assert risk["missing_element_labels"] == ["董事会决议程序"]
    assert issues["MAP_REVISION"]["specific_clause_ids"] == ["C2"]


def test_putback_event_uses_configured_market_source() -> None:
    case = sample()
    case["facts"]["market"]["source_id"] = "S1"
    case["sources"] = [source for source in case["sources"] if source["id"] != "S2"]
    hard = build_draft(case)["hard_facts"]
    putback = next(event for event in hard["events"] if event["event_id"] == "EV_PUTBACK")
    assert putback["source_id"] == "S1"
    evidence = next(
        item for item in hard["evidence"] if item["ref"] == "E:EVENT:EV_PUTBACK"
    )
    assert evidence["source_id"] == "S1"
    assert evidence["source_name"] == "合成可转债募集说明书条款摘录"


def test_missing_sources_is_rejected() -> None:
    case = sample()
    case["sources"] = []
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "sources" in str(exc)
    else:
        raise AssertionError("empty sources must be rejected")


def test_unknown_source_is_rejected() -> None:
    case = sample()
    case["facts"]["clauses"][0]["source_id"] = "S9"
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "source_id" in str(exc)
    else:
        raise AssertionError("unknown source must be rejected")


def test_duplicate_clause_id_is_rejected() -> None:
    case = sample()
    case["facts"]["clauses"][1]["clause_id"] = "C1"
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "条款 id 重复" in str(exc)
    else:
        raise AssertionError("duplicate clause id must be rejected")


def test_out_of_range_price_is_rejected() -> None:
    case = sample()
    case["facts"]["bond"]["stock_price"] = -1
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "不能小于" in str(exc)
    else:
        raise AssertionError("negative price must be rejected")


def test_digest_is_stable() -> None:
    case = sample()
    assert canonical_digest(case) == canonical_digest(sample())


def test_cli_writes_facts(tmp_path: Path) -> None:
    out = tmp_path / "facts.json"
    result = runner.invoke(app, ["intake", "--input", str(SAMPLE_PATH), "--out", str(out)])
    assert result.exit_code == 0, result.output
    draft = json.loads(out.read_text(encoding="utf-8"))
    assert draft["status"] == "facts_ready"
    assert draft["hard_facts"]["issue_count"] == 5


def test_web_intake_rejects_empty_sources() -> None:
    case = sample()
    case["sources"] = []
    response = client.post("/api/intake", json=case)
    assert response.status_code == 422
    assert "sources" in response.json()["detail"]
