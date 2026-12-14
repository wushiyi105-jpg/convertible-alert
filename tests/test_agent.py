"""Stage C tests: read-only tools, tool-then-final planning, agent flow and BYOK."""
from __future__ import annotations

import copy
import json
import threading
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    ModelHandler,
    SyntheticModelServer,
    valid_model_output,
)
from fastapi.testclient import TestClient

from convertible_alert.domain.ai_settings import (
    apply_env,
    clear_key,
    probe_saved,
    save_settings,
    seal,
    settings_view,
    unseal,
)
from convertible_alert.domain.analysis import compute_hard_facts
from convertible_alert.domain.engine import (
    confirm_warning,
    get_warning,
    run_agent_warning,
    run_model_warning,
)
from convertible_alert.domain.model import ModelOutputError
from convertible_alert.domain.plan import (
    PlanError,
    PlanStepLimitError,
    run_plan,
    validate_plan,
)
from convertible_alert.domain.tools import ToolArgumentError, ToolRegistry
from convertible_alert.iface.web import app as web_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "convertible-alert-case.json"
client = TestClient(web_app)


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def hard_facts() -> dict[str, Any]:
    return compute_hard_facts(sample())


def obs_digest(observation: dict[str, Any]) -> str:
    payload = {key: value for key, value in observation.items() if key != "observation_sha256"}
    return sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def tool_step(tool: str, args: dict[str, str], reason: str = "需要核对硬事实") -> dict[str, Any]:
    return {"action": "tool", "tool": tool, "args": args, "reason": reason}


def final_step(output: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"action": "final", "output": output or valid_model_output()}


def test_registry_returns_hashed_observations() -> None:
    registry = ToolRegistry(hard_facts())
    profile = registry.call("case_profile", {})
    assert profile["case_id"] == "convertible-alert-synthetic-001"
    assert profile["counts"]["issues"] == 5
    assert len(profile["observation_sha256"]) == 64

    event = registry.call("event_detail", {"event_id": "EV_REVISION"})
    assert event["status"] == "triggered"
    clause = registry.call("clause_lookup", {"clause_id": "C2"})
    assert "向下修正" in clause["title"]
    issue = registry.call("issue_detail", {"issue_id": "RISK_PUTBACK_PRICE"})
    assert issue["kind"] == "risk"
    assert issue["missing_element_labels"]
    checklist = registry.call("required_checklist", {"event_id": "EV_REVISION"})
    assert "board_resolution" in checklist["elements"]
    evidence = registry.call("evidence_lookup", {"ref": "E:CLAUSE:C2"})
    assert evidence["source_id"] == "S1"


@pytest.mark.parametrize(
    ("tool", "args", "fragment"),
    [
        ("nope", {}, "未知工具"),
        ("event_detail", {}, "缺少参数"),
        ("event_detail", {"event_id": "EV_REVISION", "extra": "x"}, "不接受参数"),
        ("event_detail", {"event_id": 3}, "非空字符串"),
        ("clause_lookup", {"clause_id": "C9"}, "未知条款"),
        ("evidence_lookup", {"ref": "E:NOPE"}, "未知证据"),
    ],
)
def test_registry_rejects_bad_calls(tool: str, args: dict[str, Any], fragment: str) -> None:
    registry = ToolRegistry(hard_facts())
    with pytest.raises(ToolArgumentError) as excinfo:
        registry.call(tool, args)
    assert fragment in str(excinfo.value)


def test_run_plan_tool_then_final() -> None:
    decisions = [
        tool_step("event_detail", {"event_id": "EV_REVISION"}, "先看下修事件状态"),
        tool_step("issue_detail", {"issue_id": "MAP_REVISION"}, "再看候选条款池"),
        final_step(),
    ]
    calls: list[list[dict[str, Any]]] = []

    def decide(messages: list[dict[str, Any]]) -> dict[str, Any]:
        calls.append(list(messages))
        return decisions.pop(0)

    hard = hard_facts()
    result = run_plan(decide, hard, lambda output, facts: _validate(output, facts))
    assert result["step_count"] == 3
    assert result["tools_used"] == ["event_detail", "issue_detail"]
    assert result["trace"][-1]["action"] == "final"
    assert result["trace"][0]["observation_sha256"]
    assert "TOOL_RESULT" in calls[2][-1]["content"]
    validate_plan(result, result["warning"])


def _validate(output: Any, facts: dict[str, Any]) -> dict[str, Any]:
    from convertible_alert.domain.model import validate_model_output

    return validate_model_output(output, facts)


def test_run_plan_rejects_final_first() -> None:
    with pytest.raises(PlanError) as excinfo:
        run_plan(lambda messages: final_step(), hard_facts(), _validate)
    assert "调用任何工具前" in str(excinfo.value)


def test_run_plan_rejects_step_limit() -> None:
    def decide(messages: list[dict[str, Any]]) -> dict[str, Any]:
        return tool_step("case_profile", {}, "反复查看档案")

    with pytest.raises(PlanStepLimitError):
        run_plan(decide, hard_facts(), _validate)


def test_run_plan_records_tool_error_and_recovers() -> None:
    decisions = [
        tool_step("event_detail", {"event_id": "EV_UNKNOWN"}, "试探未知事件"),
        tool_step("case_profile", {}, "回到档案"),
        final_step(),
    ]

    def decide(messages: list[dict[str, Any]]) -> dict[str, Any]:
        return decisions.pop(0)

    result = run_plan(decide, hard_facts(), _validate)
    assert result["trace"][0]["ok"] is False
    assert "未知事件" in result["trace"][0]["error"]
    assert result["tools_used"] == ["case_profile"]


def test_validate_plan_rejects_bad_trace() -> None:
    hard = hard_facts()
    warning = _validate(valid_model_output(), hard)
    with pytest.raises(PlanError):
        validate_plan({"trace": [], "tool_version": "1.0", "step_count": 0}, warning)
    with pytest.raises(PlanError):
        validate_plan(
            {
                "trace": [{"step": 1, "action": "final", "ok": True}],
                "tool_version": "1.0",
                "step_count": 1,
            },
            warning,
        )


def test_validate_plan_replays_observation_and_messages() -> None:
    hard = hard_facts()
    decisions = [
        tool_step("case_profile", {}),
        final_step(),
    ]
    result = run_plan(lambda messages: decisions.pop(0), hard, _validate)
    validate_plan(result, result["warning"], hard)
    tampered = copy.deepcopy(result)
    tampered["trace"][0]["observation"]["counts"]["issues"] = 99
    tampered["trace"][0]["observation"]["observation_sha256"] = obs_digest(
        tampered["trace"][0]["observation"]
    )
    tampered["trace"][0]["observation_sha256"] = tampered["trace"][0]["observation"][
        "observation_sha256"
    ]
    with pytest.raises(PlanError, match="重放"):
        validate_plan(tampered, tampered["warning"], hard)


def _agent_document(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    model_endpoint.responses = [
        json.dumps(tool_step("case_profile", {})),
        json.dumps(final_step()),
    ]
    return run_agent_warning(sample())


def test_confirm_rejects_tampered_tool_observation(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    observation = tampered["plan"]["trace"][0]["observation"]
    observation["counts"]["issues"] = 99
    observation["observation_sha256"] = obs_digest(observation)
    tampered["plan"]["trace"][0]["observation_sha256"] = observation["observation_sha256"]
    with pytest.raises(ModelOutputError, match="重放"):
        confirm_warning(tampered)
    assert get_warning("convertible-alert-synthetic-001") is None


def test_confirm_rejects_tampered_observation_when_sha_not_fixed(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    tampered["plan"]["trace"][0]["observation"]["counts"]["issues"] = 99
    with pytest.raises(ModelOutputError, match="observation_sha256"):
        confirm_warning(tampered)


def test_confirm_rejects_tampered_plan_messages(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    tampered["plan"]["messages_sha256"] = "0" * 64
    with pytest.raises(ModelOutputError, match="messages_sha256"):
        confirm_warning(tampered)


def test_confirm_rejects_actual_six_step_plan(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    tool = tampered["plan"]["trace"][0]
    final = tampered["plan"]["trace"][-1]
    trace = []
    for step in range(1, 6):
        entry = copy.deepcopy(tool)
        entry["step"] = step
        trace.append(entry)
    final = copy.deepcopy(final)
    final["step"] = 6
    trace.append(final)
    tampered["plan"]["trace"] = trace
    tampered["plan"]["step_count"] = 6
    tampered["plan"]["tool_step_limit"] = 6
    tampered["plan"]["tools_used"] = ["case_profile"] * 5
    with pytest.raises(ModelOutputError, match="1..5"):
        confirm_warning(tampered)


def test_confirm_rejects_stage_downgrade(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    tampered["stage"] = "base"
    with pytest.raises(ModelOutputError, match="schema_version"):
        confirm_warning(tampered)


def test_confirm_rejects_final_attribution_change(
    model_endpoint: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _agent_document(model_endpoint, tmp_path, monkeypatch)
    tampered = copy.deepcopy(document)
    tampered["plan"]["trace"][-1]["selected_count"] = 99
    with pytest.raises(ModelOutputError, match="selected_count"):
        confirm_warning(tampered)


def test_agent_end_to_end_and_confirm(model_endpoint: Any, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    model_endpoint.responses = [
        json.dumps(tool_step("event_detail", {"event_id": "EV_REVISION"})),
        json.dumps(tool_step("issue_detail", {"issue_id": "MAP_REVISION"})),
        json.dumps(final_step()),
    ]
    document = run_agent_warning(sample())
    assert document["stage"] == "agent"
    assert document["schema_version"] == "0.3"
    assert document["plan"]["step_count"] == 3
    assert document["plan"]["tools_used"] == ["event_detail", "issue_detail"]
    assert document["capabilities"]["planning"]["step_count"] == 3
    assert document["warning"]["selected_count"] == 4

    record, created = confirm_warning(document)
    assert created is True
    assert record["status"] == "confirmed"
    assert record["plan"]["trace"][0]["action"] == "tool"

    tampered = json.loads(json.dumps(document))
    tampered["model_output"]["summary"] = "被改过的摘要"
    with pytest.raises(ModelOutputError):
        confirm_warning(tampered)

    no_plan = json.loads(json.dumps(document))
    no_plan["plan"]["trace"] = []
    with pytest.raises(ModelOutputError):
        confirm_warning(no_plan)


def test_web_agent_requires_model(monkeypatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    response = client.post("/api/agent", json=sample())
    assert response.status_code == 503
    assert "模型未配置" in response.json()["detail"]


def test_web_agent_and_pages(model_endpoint: Any, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    model_endpoint.responses = [
        json.dumps(tool_step("case_profile", {})),
        json.dumps(final_step()),
    ]
    response = client.post("/api/agent", json=sample())
    assert response.status_code == 200, response.text
    document = response.json()
    assert document["plan"]["step_count"] == 2

    for path in ("/", "/app", "/cases", "/assistant", "/settings/ai", "/help", "/healthz"):
        page = client.get(path)
        assert page.status_code == 200, path

    saved = client.post("/api/confirm", json={"review": document})
    assert saved.status_code == 200
    case_id = saved.json()["case_id"]
    detail = client.get(f"/cases/{case_id}")
    assert detail.status_code == 200
    assert case_id in detail.text

    listing = client.get("/api/cases")
    assert listing.status_code == 200
    assert listing.json()["stats"]["records"] >= 1

    evidence_dir = ROOT / "test-evidence"
    evidence_dir.mkdir(exist_ok=True)
    bundle = {
        "task_id": "next40-03-convertible-alert-fix-611e18c-20261214",
        "stage": "agent",
        "schema_version": document["schema_version"],
        "plan": {
            "protocol": document["capabilities"]["planning"]["protocol"],
            "tool_version": document["plan"]["tool_version"],
            "step_count": document["plan"]["step_count"],
            "tools_used": document["plan"]["tools_used"],
            "trace": [
                {
                    "step": step["step"],
                    "action": step["action"],
                    "ok": step["ok"],
                    "tool": step.get("tool"),
                    "args": step.get("args"),
                    "observation_sha256": step.get("observation_sha256"),
                    "output_sha256": step.get("output_sha256"),
                }
                for step in document["plan"]["trace"]
            ],
        },
        "model_run": document["model_run"],
        "hard_facts_sha256": document["hard_facts"]["hard_facts_sha256"],
        "selected": [
            {"issue_id": item["issue_id"], "kind": item["kind"], "priority": item["priority"]}
            for item in document["warning"]["items"]
        ],
        "formal_object_id": saved.json()["id"],
        "formal_object_status": saved.json()["review"]["status"],
    }
    (evidence_dir / "convertible-alert-agent-http.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def test_byok_seal_mask_and_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_SALT", "synthetic-salt")
    for key in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    view = save_settings("https://api.example.com/v1", "example-model", "sk-synthetic-9999")
    assert view["configured"] is True
    assert view["key_mask"] == "••••9999"
    assert "sk-synthetic" not in json.dumps(view, ensure_ascii=False)

    assert unseal(seal("sk-round-trip")) == "sk-round-trip"
    applied = apply_env()
    assert applied["applied"] is True
    assert applied["source"] == "app"
    import os

    assert not os.getenv("LLM_BASE_URL")
    assert not os.getenv("LLM_MODEL")
    assert not os.getenv("LLM_API_KEY")

    cleared = clear_key()
    assert cleared["key_mask"] == ""
    assert cleared["effective_key_mask"] == ""
    assert settings_view()["model"] == "example-model"
    for key in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        os.environ.pop(key, None)


def test_settings_reload_between_a_and_b_and_clear(
    model_endpoint: Any, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_SALT", "synthetic-salt")
    for key in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    server_b = SyntheticModelServer(("127.0.0.1", 0), ModelHandler)
    server_b.content = json.dumps(valid_model_output(), ensure_ascii=False)
    server_b.forced_status = 200
    server_b.last_request = {}
    server_b.responses = []
    server_b.requests = []
    server_b.replies = []
    server_b.auth_headers = []
    thread_b = threading.Thread(target=server_b.serve_forever, daemon=True)
    thread_b.start()
    try:
        url_a = f"http://127.0.0.1:{model_endpoint.server_port}/v1"
        url_b = f"http://127.0.0.1:{server_b.server_port}/v1"
        save_settings(url_a, "model-a", "sk-a-0001")
        first = probe_saved()
        assert first["ok"] is True
        assert model_endpoint.auth_headers[-1] == "Bearer sk-a-0001"
        assert model_endpoint.requests[-1]["model"] == "model-a"

        save_settings(url_b, "model-b", "sk-b-0002")
        view = settings_view()
        assert view["model"] == "model-b"
        assert view["effective_model"] == "model-b"
        assert view["key_mask"] == "••••0002"
        second = run_model_warning(sample())
        assert second["model_run"]["model"] == "model-b"
        assert server_b.auth_headers[-1] == "Bearer sk-b-0002"
        assert server_b.requests[-1]["model"] == "model-b"
        assert len(model_endpoint.requests) == 1

        clear_key()
        cleared = settings_view()
        assert cleared["key_mask"] == ""
        assert cleared["effective_key_mask"] == ""
        third = probe_saved()
        assert third["ok"] is True
        assert server_b.auth_headers[-1] == ""
        assert all(header != "Bearer sk-a-0001" for header in server_b.auth_headers)
    finally:
        server_b.shutdown()
        thread_b.join(timeout=2)


def test_settings_external_env_precedence_is_labeled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    monkeypatch.setenv("CONVERTIBLE_ALERT_SALT", "synthetic-salt")
    monkeypatch.setenv("LLM_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.setenv("LLM_API_KEY", "env-key-9999")
    save_settings("https://app.example.com/v1", "app-model", "app-key-0001")
    view = settings_view()
    assert view["model_source"] == "env"
    assert view["key_source"] == "env"
    assert view["effective_model"] == "env-model"
    assert view["effective_key_mask"] == "••••9999"
    assert view["env_fields"] == ["LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"]
    applied = apply_env()
    assert applied["source"] == "env"
    import os

    assert os.environ["LLM_MODEL"] == "env-model"
    assert os.environ["LLM_API_KEY"] == "env-key-9999"
    clear_key()
    assert settings_view()["key_mask"] == ""
    assert settings_view()["effective_key_mask"] == "••••9999"


def test_byok_rejects_bad_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CONVERTIBLE_ALERT_DB", str(tmp_path / "warnings.db"))
    from convertible_alert.domain.ai_settings import SettingsError

    with pytest.raises(SettingsError):
        save_settings("ftp://example.com", "m", "")
