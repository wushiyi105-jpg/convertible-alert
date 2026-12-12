"""Read-only tool surface for the convertible-bond clause-event agent.

The runtime model may only inspect deterministic facts through these tools; it
cannot add clauses, events or numbers. Every observation is hashed so the plan
trace can be audited after the fact.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "case_profile": {
        "summary": "转债档案、关注点与四个触发事件的当前状态",
        "args": {},
    },
    "event_detail": {
        "summary": "单个触发事件的规则、观测天数、阈值与状态",
        "args": {"event_id": "EV_FORCED / EV_REVISION / EV_PUTBACK / EV_MATURITY"},
    },
    "clause_lookup": {
        "summary": "公告条款原文、要素标签与来源",
        "args": {"clause_id": "条款编号，如 C1"},
    },
    "issue_detail": {
        "summary": "规则生成的候选事项：类型、条款池、缺口要素与可用证据",
        "args": {"issue_id": "候选事项编号，如 MAP_REVISION"},
    },
    "required_checklist": {
        "summary": "某触发事件要求的条款必备要素清单",
        "args": {"event_id": "EV_FORCED / EV_REVISION / EV_PUTBACK / EV_MATURITY"},
    },
    "evidence_lookup": {
        "summary": "按证据引用查原文、来源与版本",
        "args": {"ref": "证据引用，如 E:CLAUSE:C2"},
    },
}


class ToolArgumentError(ValueError):
    """Raised when a plan asks for an unknown tool or malformed arguments."""


def _digest(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _trim(text: str, limit: int = 220) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


class ToolRegistry:
    """Immutable view over one case's hard facts."""

    def __init__(self, hard_facts: dict[str, Any]) -> None:
        self.hard_facts = hard_facts
        self.events = {event["event_id"]: event for event in hard_facts["events"]}
        self.clauses = {clause["clause_id"]: clause for clause in hard_facts["clauses"]}
        self.issues = {issue["issue_id"]: issue for issue in hard_facts["issues"]}
        self.evidence = {item["ref"]: item for item in hard_facts["evidence"]}

    @property
    def names(self) -> list[str]:
        return sorted(TOOL_SPECS)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "summary": spec["summary"], "args": spec["args"]}
            for name, spec in sorted(TOOL_SPECS.items())
        ]

    def call(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        if name not in TOOL_SPECS:
            raise ToolArgumentError(f"未知工具 {name!r}；可用：{', '.join(self.names)}")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ToolArgumentError("工具参数必须是对象")
        required = set(TOOL_SPECS[name]["args"])
        unknown = set(args) - required
        missing = required - set(args)
        if unknown:
            raise ToolArgumentError(f"{name} 不接受参数：{', '.join(sorted(unknown))}")
        if missing:
            raise ToolArgumentError(f"{name} 缺少参数：{', '.join(sorted(missing))}")
        for key, value in args.items():
            if not isinstance(value, str) or not value.strip():
                raise ToolArgumentError(f"{name}.{key} 必须是非空字符串")
            args[key] = value.strip()
        handler = getattr(self, "_" + name)
        observation = handler(**args)
        observation["tool"] = name
        observation["tool_version"] = TOOL_VERSION
        observation["observation_sha256"] = _digest(observation)
        return observation

    def _case_profile(self) -> dict[str, Any]:
        hard = self.hard_facts
        bond = hard["bond"]
        return {
            "case_id": hard["case_id"],
            "issuer": hard["issuer"],
            "as_of": hard["as_of"],
            "bond": {
                "code": bond["code"],
                "name": bond["name"],
                "outstanding_yi": bond["outstanding_yi"],
                "conversion_price": bond["conversion_price"],
                "stock_price": bond["stock_price"],
                "price_ratio": bond["price_ratio"],
                "remaining_days": bond["remaining_days"],
                "maturity_date": bond["maturity_date"],
            },
            "user_focus": hard["focus_points"],
            "events": [
                {
                    "event_id": event["event_id"],
                    "label": event["label"],
                    "status": event["status"],
                    "status_label": event["status_label"],
                    "display": event["display"],
                }
                for event in hard["events"]
            ],
            "counts": {
                "issues": hard["issue_count"],
                "mapping": hard["mapping_issue_count"],
                "gap": hard["gap_issue_count"],
                "risk": hard["risk_issue_count"],
                "evidence": hard["evidence_count"],
            },
        }

    def _event_detail(self, event_id: str) -> dict[str, Any]:
        event = self.events.get(event_id)
        if event is None:
            known = ", ".join(sorted(self.events))
            raise ToolArgumentError(f"未知事件 {event_id!r}；可用：{known}")
        return dict(event)

    def _clause_lookup(self, clause_id: str) -> dict[str, Any]:
        clause = self.clauses.get(clause_id)
        if clause is None:
            raise ToolArgumentError(
                f"未知条款 {clause_id!r}；可用：{', '.join(sorted(self.clauses))}"
            )
        return {
            "clause_id": clause["clause_id"],
            "title": clause["title"],
            "text": clause["text"],
            "event_tags": clause["event_tags"],
            "elements": clause["elements"],
            "generic": clause["generic"],
            "source_id": clause["source_id"],
        }

    def _issue_detail(self, issue_id: str) -> dict[str, Any]:
        issue = self.issues.get(issue_id)
        if issue is None:
            raise ToolArgumentError(
                f"未知候选事项 {issue_id!r}；可用：{', '.join(sorted(self.issues))}"
            )
        payload = {
            key: issue[key]
            for key in (
                "issue_id",
                "kind",
                "title",
                "event_id",
                "event_label",
                "event_status",
                "event_status_label",
                "focus_key",
                "focus_label",
                "clause_pool",
                "specific_clause_ids",
                "generic_clause_ids",
                "missing_element_labels",
                "required_elements",
                "source_ids",
                "evidence_refs",
            )
            if key in issue
        }
        payload["clause_ids"] = [clause["clause_id"] for clause in issue.get("clauses", [])]
        payload["evidence"] = [
            {"ref": item["ref"], "label": item["label"], "display": _trim(item["display"])}
            for item in self.hard_facts["evidence"]
            if item["ref"] in issue["evidence_refs"]
        ]
        return payload

    def _required_checklist(self, event_id: str) -> dict[str, Any]:
        event = self.events.get(event_id)
        if event is None:
            raise ToolArgumentError(f"未知事件 {event_id!r}")
        required = [
            item
            for item in self.hard_facts["evidence"]
            if item["ref"] == f"E:REQUIRED:{event_id}"
        ]
        if not required:
            raise ToolArgumentError(f"事件 {event_id} 没有必备要素记录")
        return {
            "event_id": event_id,
            "event_label": event["label"],
            "elements": required[0]["elements"],
            "display": required[0]["display"],
        }

    def _evidence_lookup(self, ref: str) -> dict[str, Any]:
        item = self.evidence.get(ref)
        if item is None:
            raise ToolArgumentError(f"未知证据引用 {ref!r}")
        return {
            "ref": item["ref"],
            "kind": item["kind"],
            "label": item["label"],
            "display": _trim(item["display"], 300),
            "source_id": item["source_id"],
            "source_name": item["source_name"],
            "source_version": item["source_version"],
        }


__all__ = [
    "TOOL_SPECS",
    "TOOL_STEP_LIMIT",
    "TOOL_VERSION",
    "ToolArgumentError",
    "ToolRegistry",
]
