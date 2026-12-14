"""Remote-CI evidence for real confirmed artifacts and same-input dual finals."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import valid_model_output, valid_model_output_b

from convertible_alert.domain.engine import (
    confirm_warning,
    run_agent_warning,
    write_artifacts,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "convertible-alert-case.json"


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def tool_step(tool: str, args: dict[str, str], reason: str = "需要核对硬事实") -> dict[str, Any]:
    return {"action": "tool", "tool": tool, "args": args, "reason": reason}


def final_step(output: dict[str, Any]) -> dict[str, Any]:
    return {"action": "final", "output": output}


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def test_same_input_dual_final_artifacts_and_recovery(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    evidence = ROOT / "test-evidence"
    evidence.mkdir(exist_ok=True)
    write_json(evidence / "convertible-alert-fixed-input.json", sample())

    records: dict[str, dict[str, Any]] = {}
    artifacts: dict[str, tuple[Path, Path]] = {}
    for label, output in (("a", valid_model_output()), ("b", valid_model_output_b())):
        model_endpoint.responses = [
            json.dumps(tool_step("case_profile", {})),
            json.dumps(final_step(output)),
        ]
        document = run_agent_warning(sample())
        assert document["plan"]["tool_version"] == "1.0"
        record, created = confirm_warning(document)
        assert created is True
        assert record["status"] == "confirmed"
        assert record["plan"]["step_count"] == 2
        records[label] = record
        artifacts[label] = write_artifacts(record, evidence / f"artifact-{label}")

    assert records["a"]["id"] != records["b"]["id"]
    assert records["a"]["input_sha256"] == records["b"]["input_sha256"]
    assert records["a"]["model_run"]["output_sha256"] != records["b"]["model_run"]["output_sha256"]
    assert len(records["a"]["warning"]["items"]) != len(records["b"]["warning"]["items"])

    write_json(
        evidence / "convertible-alert-model-exchange.json",
        {
            "requests": model_endpoint.requests,
            "replies": model_endpoint.replies,
            "authorization_headers": model_endpoint.auth_headers,
        },
    )
    for label, record in records.items():
        write_json(evidence / f"convertible-alert-plan-{label}.json", record["plan"])
    write_json(
        evidence / "convertible-alert-record-a.json",
        records["a"],
    )
    write_json(
        evidence / "convertible-alert-record-b.json",
        records["b"],
    )

    manifest: dict[str, Any] = {
        "task_id": "next40-03-convertible-alert-fix-611e18c-20261214",
        "case_id": records["a"]["case_id"],
        "input_sha256": records["a"]["input_sha256"],
        "records": {
            label: {
                "id": record["id"],
                "output_sha256": record["model_run"]["output_sha256"],
                "selected_count": record["warning"]["selected_count"],
                "artifact_json": file_sha(artifacts[label][0]),
                "artifact_markdown": file_sha(artifacts[label][1]),
            }
            for label, record in records.items()
        },
        "files": {
            path.name: file_sha(path)
            for path in sorted(evidence.glob("convertible-alert-*.*"))
            if path.is_file() and path.name != "convertible-alert-manifest.json"
        },
    }
    write_json(evidence / "convertible-alert-manifest.json", manifest)


def test_tool_error_recovery_is_archived(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    model_endpoint.responses = [
        json.dumps(tool_step("event_detail", {"event_id": "EV_UNKNOWN"}, "试探未知事件")),
        json.dumps(tool_step("case_profile", {}, "根据错误反馈改查档案")),
        json.dumps(final_step(valid_model_output())),
    ]
    document = run_agent_warning(sample())
    assert document["plan"]["trace"][0]["ok"] is False
    assert document["plan"]["trace"][1]["ok"] is True
    record, created = confirm_warning(document)
    assert created is True
    assert record["status"] == "confirmed"
    evidence = ROOT / "test-evidence"
    write_json(evidence / "convertible-alert-recovery-record.json", record)
    write_json(evidence / "convertible-alert-recovery-plan.json", record["plan"])
    write_json(
        evidence / "convertible-alert-recovery-exchange.json",
        {
            "requests": model_endpoint.requests,
            "replies": model_endpoint.replies,
            "authorization_headers": model_endpoint.auth_headers,
        },
    )
