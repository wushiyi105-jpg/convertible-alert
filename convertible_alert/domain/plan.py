"""Two-phase planning protocol: the model must inspect facts before it decides.

Each turn the runtime model returns either a ``tool`` action (one read-only
lookup, with a stated reason) or a ``final`` action carrying the warning sheet.
A final answer before at least one successful tool call is rejected, and the
step budget is hard-limited.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from convertible_alert.domain.model import ModelOutputError
from convertible_alert.domain.tools import (
    TOOL_SPECS,
    TOOL_STEP_LIMIT,
    TOOL_VERSION,
    ToolArgumentError,
    ToolRegistry,
)

PLAN_VERSION = "1.0"
MAX_REASON = 240

SYSTEM_PROMPT = (
    "你是可转债公告条款事件预警助手，不做投资建议或交易推荐。你必须先调用只读工具查看"
    "硬事实，再输出正式预警单。每一轮只输出一个 JSON 对象，二选一：\n"
    '1) {"action":"tool","tool":"工具名","args":{...},"reason":"为什么需要这项信息"}\n'
    '2) {"action":"final","output":{...预警单...}}\n'
    "工具只能读取已有硬事实；不得新增条款、事件、候选事项、数字或来源。"
    "在输出 final 之前至少成功调用一次工具，最多 {limit} 步。"
    "final.output 的格式：summary（中文，300 字以内）、items（3-5 项，每项含 issue_id、"
    "priority（1-5 整数）、clause_ids、judgement、verification_note、action、source_refs、"
    "evidence_refs）。必须至少选择一项 mapping 与一项 gap 或 risk，且覆盖用户关注点。"
    "数字必须逐字来自工具返回的 display/value，不得自行计算。"
)


class PlanError(ModelOutputError):
    """Raised when the plan trace violates the protocol."""


class PlanStepLimitError(PlanError):
    """Raised when the model exceeds the tool-step budget."""


def _sha(payload: Any) -> str:
    if isinstance(payload, str):
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


def tool_catalog() -> list[dict[str, Any]]:
    return [
        {"name": name, "summary": spec["summary"], "args": spec["args"]}
        for name, spec in sorted(TOOL_SPECS.items())
    ]


def _check_decision(decision: Any, step: int) -> tuple[str, dict[str, Any]]:
    if not isinstance(decision, dict):
        raise PlanError(f"第 {step} 步决策必须是 JSON 对象")
    action = decision.get("action")
    if action not in {"tool", "final"}:
        raise PlanError(f"第 {step} 步 action 必须是 tool 或 final，收到 {action!r}")
    if action == "tool":
        tool = decision.get("tool")
        if not isinstance(tool, str) or tool not in TOOL_SPECS:
            raise PlanError(f"第 {step} 步 tool 无效：{tool!r}")
        args = decision.get("args", {})
        if not isinstance(args, dict):
            raise PlanError(f"第 {step} 步 args 必须是对象")
        reason = decision.get("reason")
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > MAX_REASON:
            raise PlanError(f"第 {step} 步 reason 必须非空且不超过 {MAX_REASON} 字")
        return "tool", {"tool": tool, "args": args, "reason": reason.strip()}
    if "output" not in decision:
        raise PlanError(f"第 {step} 步 final 缺少 output")
    return "final", {"output": decision["output"]}


def run_plan(
    decide: Callable[[list[dict[str, Any]]], dict[str, Any]],
    hard_facts: dict[str, Any],
    validate_output: Callable[[Any, dict[str, Any]], dict[str, Any]],
    limit: int = TOOL_STEP_LIMIT,
) -> dict[str, Any]:
    """Drive the tool/final loop and return a validated plan result."""
    registry = ToolRegistry(hard_facts)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT.replace("{limit}", str(limit))},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "task": "先查后定：查看事件、条款、候选事项与必备要素，再输出预警单",
                    "case_id": hard_facts["case_id"],
                    "user_focus": hard_facts["focus_points"],
                    "issue_ids": [issue["issue_id"] for issue in hard_facts["issues"]],
                    "tools": tool_catalog(),
                    "hard_fact_digest": hard_facts["hard_facts_sha256"],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    ]
    trace: list[dict[str, Any]] = []
    tools_used: list[str] = []
    for step in range(1, limit + 1):
        decision = decide(messages)
        action, payload = _check_decision(decision, step)
        if action == "tool":
            entry: dict[str, Any] = {
                "step": step,
                "action": "tool",
                "tool": payload["tool"],
                "args": payload["args"],
                "reason": payload["reason"],
            }
            try:
                observation = registry.call(payload["tool"], payload["args"])
            except ToolArgumentError as exc:
                entry.update({"ok": False, "error": str(exc)})
                trace.append(entry)
                messages.append(
                    {
                        "role": "user",
                        "content": json.dumps(
                            {"tool_error": str(exc), "available": registry.names},
                            ensure_ascii=False,
                        ),
                    }
                )
                continue
            entry.update(
                {
                    "ok": True,
                    "observation": observation,
                    "observation_sha256": observation["observation_sha256"],
                }
            )
            trace.append(entry)
            tools_used.append(payload["tool"])
            messages.append(
                {
                    "role": "user",
                    "content": "TOOL_RESULT "
                    + json.dumps(observation, ensure_ascii=False, sort_keys=True),
                }
            )
            continue
        if not any(entry.get("ok") and entry["action"] == "tool" for entry in trace):
            raise PlanError("模型在调用任何工具前就尝试输出 final")
        warning = validate_output(payload["output"], hard_facts)
        trace.append(
            {
                "step": step,
                "action": "final",
                "ok": True,
                "output_sha256": warning["output_sha256"],
                "selected_count": warning["selected_count"],
            }
        )
        return {
            "plan_version": PLAN_VERSION,
            "tool_version": TOOL_VERSION,
            "tool_step_limit": limit,
            "step_count": len(trace),
            "tools_used": tools_used,
            "trace": trace,
            "warning": warning,
            "output": payload["output"],
            "output_sha256": warning["output_sha256"],
            "messages_sha256": _sha(messages),
        }
    raise PlanStepLimitError(f"规划超过 {limit} 步仍未输出 final")


def validate_plan(plan: Any, warning: dict[str, Any]) -> None:
    """Re-check a stored plan before confirmation."""
    if not isinstance(plan, dict):
        raise PlanError("plan 必须是对象")
    trace = plan.get("trace")
    if not isinstance(trace, list) or not trace:
        raise PlanError("plan.trace 不能为空")
    if plan.get("tool_version") != TOOL_VERSION:
        raise PlanError("plan.tool_version 不匹配")
    if plan.get("step_count") != len(trace):
        raise PlanError("plan.step_count 与 trace 长度不一致")
    if trace[-1].get("action") != "final" or not trace[-1].get("ok"):
        raise PlanError("plan 最后一步必须是成功的 final")
    tool_steps = [entry for entry in trace if entry.get("action") == "tool" and entry.get("ok")]
    if not tool_steps:
        raise PlanError("plan 没有任何成功工具调用")
    if plan.get("output_sha256") and plan["output_sha256"] != warning["output_sha256"]:
        raise PlanError("plan.output_sha256 与正式输出不一致")


__all__ = [
    "PLAN_VERSION",
    "PlanError",
    "PlanStepLimitError",
    "SYSTEM_PROMPT",
    "run_plan",
    "tool_catalog",
    "validate_plan",
]
