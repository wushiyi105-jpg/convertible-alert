"""Business orchestration for convertible_alert: facts, model warning, confirm, export."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from convertible_alert.domain.analysis import FactInputError, compute_hard_facts, normalize_focus
from convertible_alert.domain.model import (
    ARTIFACT_KIND,
    MODEL_TASK,
    ModelConfigError,
    ModelOutputError,
    ModelTransportError,
    chat_json,
    model_status,
    now_iso,
    request_model_warning,
    request_payload_sha256,
    validate_model_output,
)
from convertible_alert.domain.plan import PlanError, run_plan, validate_plan
from convertible_alert.domain.render import render_markdown
from convertible_alert.domain.store import StoreError, get_by_case, get_by_id, save_warning
from convertible_alert.domain.tools import TOOL_STEP_LIMIT, TOOL_VERSION

REQUIRED_FIELDS = ("case_id", "title", "context", "facts", "sources", "user_focus")


class CaseValidationError(ValueError):
    """Raised when an input case misses required facts or sources."""


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("case root 必须是 JSON 对象")
    return data


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} 必须是非空字符串")
    return value.strip()


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context"):
        _text(case[field], field)
    if not isinstance(case["facts"], dict) or not case["facts"]:
        raise CaseValidationError("facts 必须是非空对象")
    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources 必须是非空数组")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] 必须是对象")
        _text(source.get("id"), f"sources[{index}].id")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")
    try:
        normalize_focus(case["user_focus"])
    except FactInputError as exc:
        raise CaseValidationError(str(exc)) from exc


def canonical_digest(case: dict[str, Any]) -> str:
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _case_snapshot(case: dict[str, Any]) -> dict[str, Any]:
    """Detach the confirmed input from caller-owned mutable structures."""
    return json.loads(json.dumps(case, ensure_ascii=False))


def source_refs(case: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "id": item["id"].strip(),
            "name": item["name"].strip(),
            "version": item["version"].strip(),
            "note": str(item.get("note", "")).strip(),
        }
        for item in case["sources"]
    ]


def _facts(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return compute_hard_facts(case)
    except FactInputError as exc:
        raise CaseValidationError(str(exc)) from exc


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    hard_facts = _facts(case)
    return {
        "schema_version": "0.2",
        "case_id": case["case_id"].strip(),
        "status": "facts_ready",
        "stage": "base",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "model_status": model_status(),
        "input_sha256": canonical_digest(case),
        "input_case": _case_snapshot(case),
        "source_refs": source_refs(case),
        "hard_facts": hard_facts,
        "notice": (
            "触发条件、价格比例、交易日计数、剩余期限和条款必备要素已由规则复算；"
            "运行模型后才会生成条款事件预警单。未配置模型、超时或非法输出时不会产生正式预警单。"
        ),
    }


def run_model_warning(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    hard_facts = _facts(case)
    result = request_model_warning(hard_facts)
    return {
        "schema_version": "0.2",
        "case_id": case["case_id"].strip(),
        "status": "model_warned",
        "stage": "base",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "input_case": _case_snapshot(case),
        "source_refs": source_refs(case),
        "hard_facts": hard_facts,
        "model_run": result["model_run"],
        "model_output": result["model_output"],
        "warning": result["warning"],
        "notice": (
            "模型结果已通过 schema、映射、要素缺口、来源和数字校验，但尚未正式保存；"
            "必须由用户显式确认后才写入本地预警单库。"
        ),
    }


def _capability_ledger(warning: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "judgement": {
            "field": "warning.items[].judgement",
            "items": warning["selected_count"],
            "note": "逐项说明条款到事件的映射、缺口或风险判断",
        },
        "explanation": {
            "field": "warning.items[].verification_note",
            "items": warning["selected_count"],
            "note": "逐项写明仍需人工核实的事项与不确定性",
        },
        "generation": {
            "field": "warning + artifact",
            "artifact_kind": ARTIFACT_KIND,
            "items": warning["selected_count"],
            "note": "生成可确认、可导出的条款事件预警单",
        },
        "planning": {
            "protocol": "tool-then-final",
            "tool_version": TOOL_VERSION,
            "tool_step_limit": TOOL_STEP_LIMIT,
            "step_count": plan["step_count"],
            "tools_used": plan["tools_used"],
            "trace": "plan.trace",
        },
    }


def run_agent_warning(case: dict[str, Any]) -> dict[str, Any]:
    """Run the tool-then-final agent; the model must inspect facts before deciding."""
    validate_case(case)
    hard_facts = _facts(case)
    status = model_status()
    if not status.get("configured"):
        raise ModelConfigError(status.get("reason", "模型未配置"))
    plan = run_plan(
        lambda messages: chat_json(messages)[0],
        hard_facts,
        validate_model_output,
    )
    warning = plan["warning"]
    run = {
        "run_id": str(uuid4()),
        "provider": "openai-compatible",
        "model": status["model"],
        "host": status["host"],
        "request_sha256": plan["messages_sha256"],
        "output_sha256": warning["output_sha256"],
        "created_at": now_iso(),
        "temperature": 0,
        "steps": plan["step_count"],
        "tool_version": TOOL_VERSION,
    }
    return {
        "schema_version": "0.3",
        "case_id": case["case_id"].strip(),
        "status": "model_warned",
        "stage": "agent",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "input_case": _case_snapshot(case),
        "source_refs": source_refs(case),
        "hard_facts": hard_facts,
        "model_run": run,
        "model_output": plan["output"],
        "warning": warning,
        "plan": {key: value for key, value in plan.items() if key != "output"},
        "capabilities": _capability_ledger(warning, plan),
        "notice": (
            "模型先通过只读工具查看事件、条款、候选事项与必备要素，再生成预警单；"
            "结果已通过 schema、映射、要素缺口、来源和数字校验，但尚未正式保存。"
        ),
    }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ModelOutputError(message)


def _same_json(left: Any, right: Any) -> bool:
    def canonical(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    return canonical(left) == canonical(right)


def confirm_warning(document: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    required = (
        "case_id",
        "status",
        "stage",
        "schema_version",
        "artifact_kind",
        "model_task",
        "input_sha256",
        "input_case",
        "source_refs",
        "hard_facts",
        "model_run",
        "model_output",
    )
    for key in required:
        if key not in document:
            raise ModelOutputError(f"预警单缺少字段: {key}")
    _require(document["status"] == "model_warned", "只能确认 model_warned 状态的结果")
    _require(document["artifact_kind"] == ARTIFACT_KIND, "artifact_kind 不匹配")
    _require(document["model_task"] == MODEL_TASK, "model_task 不匹配")
    stage = document["stage"]
    _require(stage in {"base", "agent"}, "stage 必须是 base 或 agent")
    expected_schema = "0.3" if stage == "agent" else "0.2"
    _require(
        document["schema_version"] == expected_schema,
        f"{stage} 结果 schema_version 必须是 {expected_schema}",
    )
    case_id = document["case_id"]
    _require(isinstance(case_id, str) and bool(case_id.strip()), "case_id 无效")
    input_sha = document["input_sha256"]
    _require(isinstance(input_sha, str) and len(input_sha) == 64, "input_sha256 无效")

    input_case = document["input_case"]
    _require(isinstance(input_case, dict), "input_case 无效")
    try:
        validate_case(input_case)
        expected_hard_facts = _facts(input_case)
    except (CaseValidationError, FactInputError) as exc:
        raise ModelOutputError(f"确认时原始输入校验失败：{exc}") from exc
    _require(
        str(input_case.get("case_id", "")).strip() == case_id.strip(),
        "输入 case_id 与预警单 case_id 不一致",
    )
    _require(canonical_digest(input_case) == input_sha, "原始输入摘要与 input_sha256 不一致")
    hard_facts = document["hard_facts"]
    _require(isinstance(hard_facts, dict), "hard_facts 无效")
    _require(
        _same_json(hard_facts, expected_hard_facts),
        "确认前原始输入、来源或硬事实被修改",
    )
    _require(
        _same_json(document["source_refs"], source_refs(input_case)),
        "确认前来源引用与原始输入不一致",
    )

    normalized = validate_model_output(document["model_output"], expected_hard_facts)
    run = document["model_run"]
    _require(isinstance(run, dict), "model_run 无效")
    for key in ("run_id", "model", "host", "request_sha256", "output_sha256", "created_at"):
        _require(key in run, f"model_run 缺少 {key}")
    _require(isinstance(run["run_id"], str) and bool(run["run_id"]), "model_run.run_id 无效")
    _require(isinstance(run["model"], str) and bool(run["model"]), "model_run.model 无效")
    _require(isinstance(run["host"], str) and bool(run["host"]), "model_run.host 无效")
    for key in ("request_sha256", "output_sha256"):
        _require(isinstance(run[key], str) and len(run[key]) == 64, f"model_run.{key} 无效")
    _require(
        isinstance(run["created_at"], str) and bool(run["created_at"]),
        "model_run.created_at 无效",
    )
    _require(run["output_sha256"] == normalized["output_sha256"], "模型输出在确认前被修改")

    plan_payload = document.get("plan")
    capabilities = document.get("capabilities")
    if stage == "agent":
        _require(isinstance(plan_payload, dict), "agent 结果缺少 plan")
        _require(isinstance(capabilities, dict), "agent 结果缺少 capabilities")
        try:
            validate_plan(plan_payload, normalized, expected_hard_facts)
        except PlanError as exc:
            raise ModelOutputError(f"规划轨迹校验失败：{exc}") from exc
        _require(
            run.get("steps") == plan_payload["step_count"],
            "model_run.steps 与 plan.step_count 不一致",
        )
        _require(
            run["request_sha256"] == plan_payload.get("messages_sha256"),
            "model_run.request_sha256 与 plan.messages_sha256 不一致",
        )
        planning = capabilities.get("planning")
        _require(isinstance(planning, dict), "capabilities.planning 无效")
        _require(
            planning.get("step_count") == plan_payload["step_count"],
            "capabilities.planning.step_count 与 plan 不一致",
        )
        _require(
            planning.get("tools_used") == plan_payload["tools_used"],
            "capabilities.planning.tools_used 与 plan 不一致",
        )
        _require(
            planning.get("tool_version") == TOOL_VERSION,
            "capabilities.planning.tool_version 不匹配",
        )
        _require(
            planning.get("tool_step_limit") == TOOL_STEP_LIMIT,
            "capabilities.planning.tool_step_limit 不匹配",
        )
    else:
        _require(plan_payload is None, "base 结果不能携带 plan")
        _require(capabilities is None, "base 结果不能携带 capabilities")
        _require(
            run["request_sha256"] == request_payload_sha256(expected_hard_facts, run["model"]),
            "base 结果 request_sha256 与原始输入不一致",
        )

    sources = document["source_refs"]
    _require(isinstance(sources, list) and bool(sources), "source_refs 无效")
    for index, source in enumerate(sources):
        _require(
            isinstance(source, dict)
            and isinstance(source.get("id"), str)
            and isinstance(source.get("name"), str)
            and isinstance(source.get("version"), str),
            f"source_refs[{index}] 无效",
        )
    output_snapshot = _case_snapshot(document["model_output"])
    final = {
        "schema_version": expected_schema,
        "case_id": case_id.strip(),
        "status": "confirmed",
        "stage": stage,
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": input_sha,
        "input_case": _case_snapshot(input_case),
        "source_refs": _case_snapshot(sources),
        "hard_facts": _case_snapshot(expected_hard_facts),
        "model_run": _case_snapshot(run),
        "model_output": output_snapshot,
        "warning": normalized,
        "notice": (
            "本预警单由硬规则和运行时模型共同生成；触发条件、价格比例、交易日计数、"
            "剩余期限与条款要素由规则复算，模型负责条款映射选择、缺口判断与风险核实。"
            "不构成投资建议、交易建议或法律意见。"
        ),
    }
    if stage == "agent":
        final["plan"] = _case_snapshot(plan_payload)
        final["capabilities"] = _case_snapshot(capabilities)
    return save_warning(final)


def load_document(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ModelOutputError("预警文件根必须是 JSON 对象")
    return data


def artifact_dir() -> Path:
    configured = os.getenv("CONVERTIBLE_ALERT_ARTIFACT_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.cwd() / "artifacts"


def write_artifacts(document: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_case = "".join(
        ch if ch.isalnum() or ch in "-_" else "_" for ch in document["case_id"]
    )[:80] or "case"
    stem = f"{safe_case}-条款事件预警单"
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_markdown(document), encoding="utf-8", newline="\n")
    return json_path, md_path


def get_warning(case_id: str) -> dict[str, Any] | None:
    return get_by_case(case_id)


def get_warning_by_id(record_id: str) -> dict[str, Any] | None:
    return get_by_id(record_id)


__all__ = [
    "ARTIFACT_KIND",
    "CaseValidationError",
    "FactInputError",
    "MODEL_TASK",
    "ModelConfigError",
    "ModelOutputError",
    "ModelTransportError",
    "PlanError",
    "StoreError",
    "artifact_dir",
    "build_draft",
    "canonical_digest",
    "confirm_warning",
    "get_warning",
    "get_warning_by_id",
    "load_case",
    "load_document",
    "model_status",
    "run_agent_warning",
    "run_model_warning",
    "source_refs",
    "validate_case",
    "write_artifacts",
]
