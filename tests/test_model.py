"""Model path, guards and no-fake-success tests for convertible_alert."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from convertible_alert.domain.engine import (
    ModelConfigError,
    ModelOutputError,
    ModelTransportError,
    build_draft,
    confirm_warning,
    get_warning,
    run_model_warning,
)
from convertible_alert.domain.model import model_status, validate_model_output

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "convertible-alert-case.json"


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def output_from(server: Any) -> dict[str, Any]:
    return json.loads(server.content)


def test_model_maps_clauses_and_sorts_by_priority(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    document = run_model_warning(sample())
    warning = document["warning"]
    assert document["status"] == "model_warned"
    assert document["model_run"]["model"] == "synthetic-model"
    assert warning["selected_count"] == 4
    assert warning["issue_count"] == 5
    assert warning["mapping_count"] == 2
    assert warning["non_mapping_count"] == 2
    assert [item["issue_id"] for item in warning["items"]] == [
        "MAP_REVISION",
        "GAP_MATURITY",
        "RISK_PUTBACK_PRICE",
        "MAP_PUTBACK",
    ]
    assert warning["items"][0]["priority"] == 5
    assert warning["items"][0]["clause_ids"] == ["C2"]
    assert warning["items"][0]["mapping_quality"] == "specific"
    assert warning["items"][1]["kind"] == "gap"
    assert warning["items"][2]["affected_clause_id"] == "C3"
    assert warning["deferred_issues"] == ["RISK_REVISION_BOARD"]
    assert warning["output_sha256"] == document["model_run"]["output_sha256"]
    request = model_endpoint.last_request
    assert request["model"] == "synthetic-model"
    user_payload = json.loads(request["messages"][1]["content"])
    assert "hard_facts" in user_payload
    assert user_payload["task"].startswith("把公告条款")


def test_confirmation_is_idempotent(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    document = run_model_warning(sample())
    first, created = confirm_warning(document)
    second, created_again = confirm_warning(document)
    assert created is True
    assert created_again is False
    assert first["id"] == second["id"]
    assert first["status"] == "confirmed"
    assert get_warning(first["case_id"])["id"] == first["id"]


def test_unknown_issue_and_non_integer_priority_are_rejected(model_endpoint: Any) -> None:
    output = output_from(model_endpoint)
    output["items"][0]["issue_id"] = "MAP_EVIL"
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="不在候选事项"):
        run_model_warning(sample())

    output = output_from(model_endpoint)
    output["items"][0]["issue_id"] = "MAP_REVISION"
    output["items"][0]["priority"] = 4.5
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="整数"):
        run_model_warning(sample())


def test_clause_outside_pool_and_gap_with_clause_are_rejected(model_endpoint: Any) -> None:
    original = output_from(model_endpoint)
    output = json.loads(json.dumps(original))
    output["items"][0]["clause_ids"] = ["C3"]
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="clause_pool 之外"):
        run_model_warning(sample())

    output = json.loads(json.dumps(original))
    output["items"][1]["clause_ids"] = ["C5"]
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="必须为空"):
        run_model_warning(sample())


def test_unknown_source_and_mismatched_evidence_sources_are_rejected(
    model_endpoint: Any,
) -> None:
    output = output_from(model_endpoint)
    output["items"][0]["source_refs"] = ["S9"]
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="未知来源"):
        run_model_warning(sample())

    output = output_from(model_endpoint)
    output["items"][0]["source_refs"] = ["S1"]
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="实际来源一致"):
        run_model_warning(sample())


def test_unsupported_number_is_rejected(model_endpoint: Any) -> None:
    output = output_from(model_endpoint)
    output["summary"] = "合成摘要：预计有 9.9 项缺口需要核实。"
    model_endpoint.content = json.dumps(output, ensure_ascii=False)
    with pytest.raises(ModelOutputError, match="未经硬事实支持的数字"):
        run_model_warning(sample())


def test_output_must_cover_user_focus() -> None:
    hard = build_draft(sample())["hard_facts"]
    hard["user_focus"] = ["redemption"]
    hard["focus_points"] = [{"key": "redemption", "label": "强赎触发"}]
    output = {
        "summary": "只映射下修和回售，未覆盖强赎关注点。",
        "items": [
            {
                "issue_id": "MAP_REVISION",
                "priority": 5,
                "clause_ids": ["C2"],
                "judgement": "下修条款与下修事件对应。",
                "verification_note": "需核对董事会程序。",
                "action": "调取董事会文件。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_REVISION",
                    "E:CLAUSE:C2",
                    "E:REQUIRED:EV_REVISION",
                ],
            },
            {
                "issue_id": "GAP_MATURITY",
                "priority": 4,
                "clause_ids": [],
                "judgement": "到期兑付缺少专用条款。",
                "verification_note": "需补充兑付安排。",
                "action": "要求补充专条。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_MATURITY",
                    "E:REQUIRED:EV_MATURITY",
                ],
            },
            {
                "issue_id": "MAP_PUTBACK",
                "priority": 3,
                "clause_ids": ["C3"],
                "judgement": "回售条款与观察事件对应。",
                "verification_note": "需继续跟踪。",
                "action": "保持观察。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_PUTBACK",
                    "E:CLAUSE:C3",
                    "E:REQUIRED:EV_PUTBACK",
                ],
            },
        ],
    }
    with pytest.raises(ModelOutputError, match="关注点"):
        validate_model_output(output, hard)


def test_http_failure_is_explicit(model_endpoint: Any) -> None:
    model_endpoint.forced_status = 500
    with pytest.raises(ModelTransportError, match="HTTP 500"):
        run_model_warning(sample())


def test_no_model_config_fails_without_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    with pytest.raises(ModelConfigError):
        run_model_warning(sample())
    assert get_warning("convertible-alert-synthetic-001") is None
    assert model_status()["configured"] is False


def test_tampered_output_is_rejected_on_confirm(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    document = run_model_warning(sample())
    document["model_output"]["items"][0]["judgement"] = "确认前被偷偷改过"
    with pytest.raises(ModelOutputError, match="确认前被修改"):
        confirm_warning(document)


def test_tampered_hard_facts_are_rejected_on_confirm(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    document = run_model_warning(sample())
    document["hard_facts"]["bond"]["stock_price"] = 99.0
    with pytest.raises(ModelOutputError, match="硬事实被修改"):
        confirm_warning(document)
