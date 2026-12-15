"""Deterministic convertible-bond event facts, clause pools and warning candidates."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any

FOCUS_LABELS = {
    "redemption": "强赎触发",
    "revision": "下修触发",
    "putback": "回售触发",
    "maturity": "到期安排",
    "gap": "待补条款",
    "verification": "触发风险核实",
}

FOCUS_ALIASES = {
    "redemption": "redemption",
    "强赎": "redemption",
    "强赎触发": "redemption",
    "赎回": "redemption",
    "强制赎回": "redemption",
    "revision": "revision",
    "下修": "revision",
    "下修触发": "revision",
    "转股价下修": "revision",
    "putback": "putback",
    "回售": "putback",
    "回售触发": "putback",
    "maturity": "maturity",
    "到期": "maturity",
    "到期安排": "maturity",
    "到期兑付": "maturity",
    "gap": "gap",
    "待补条款": "gap",
    "条款缺口": "gap",
    "verification": "verification",
    "触发风险": "verification",
    "触发风险核实": "verification",
    "核实": "verification",
}

EVENT_LABELS = {
    "EV_FORCED": "强制赎回触发",
    "EV_REVISION": "转股价下修触发",
    "EV_PUTBACK": "回售触发",
    "EV_MATURITY": "到期兑付安排",
}

ELEMENT_LABELS = {
    "trigger_window": "触发计算窗口",
    "threshold": "价格阈值",
    "notice_period": "通知与公告期限",
    "redemption_price": "赎回价格",
    "board_resolution": "董事会决议程序",
    "implementation": "实施安排",
    "putback_price": "回售价格",
    "maturity_date": "到期日",
    "settlement": "到期兑付安排",
    "delisting": "摘牌与存续安排",
}

REQUIRED_ELEMENTS = {
    "EV_FORCED": ["trigger_window", "threshold", "notice_period", "redemption_price"],
    "EV_REVISION": ["trigger_window", "threshold", "board_resolution", "implementation"],
    "EV_PUTBACK": ["trigger_window", "threshold", "putback_price"],
    "EV_MATURITY": ["maturity_date", "settlement", "delisting"],
}

RISK_CODES = {
    "notice_period": "NOTICE",
    "redemption_price": "REDEMPTION",
    "board_resolution": "BOARD",
    "putback_price": "PRICE",
    "implementation": "IMPLEMENT",
    "maturity_date": "MATURITY",
    "settlement": "SETTLE",
    "delisting": "DELIST",
}

STATUS_LABELS = {
    "triggered": "已触发",
    "watch": "观察中",
    "not_triggered": "未触发",
}


class FactInputError(ValueError):
    """Raised when convertible-bond facts are missing, inconsistent or out of range."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise FactInputError(message)


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FactInputError(f"{field} 必须是非空字符串")
    return value.strip()


def _number(
    value: Any,
    field: str,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FactInputError(f"{field} 必须是数值")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise FactInputError(f"{field} 必须是有限数值")
    if minimum is not None and number < minimum:
        raise FactInputError(f"{field} 不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise FactInputError(f"{field} 不能大于 {maximum}")
    return number


def normalize_focus(raw: Any) -> list[str]:
    _require(isinstance(raw, list) and bool(raw), "user_focus 必须是非空数组")
    normalized: list[str] = []
    for index, item in enumerate(raw):
        _require(isinstance(item, str) and bool(item.strip()), f"user_focus[{index}] 无效")
        key = FOCUS_ALIASES.get(item.strip())
        _require(key is not None, f"未知关注点：{item!r}")
        if key not in normalized:
            normalized.append(key)
    _require(1 <= len(normalized) <= 6, "user_focus 至少一项且不能重复超过六项")
    return normalized


def _sources(case: dict[str, Any]) -> list[dict[str, Any]]:
    sources = case.get("sources")
    _require(isinstance(sources, list) and bool(sources), "sources 必须是非空数组")
    normalized = []
    seen: set[str] = set()
    for index, source in enumerate(sources):
        _require(isinstance(source, dict), f"sources[{index}] 必须是对象")
        source_id = _text(source.get("id"), f"sources[{index}].id")
        _require(source_id not in seen, f"来源 id 重复：{source_id}")
        seen.add(source_id)
        normalized.append(
            {
                "id": source_id,
                "name": _text(source.get("name"), f"sources[{index}].name"),
                "version": _text(source.get("version"), f"sources[{index}].version"),
                "note": str(source.get("note", "")).strip(),
            }
        )
    return normalized


def _bond(case: dict[str, Any], sources: list[dict[str, Any]]) -> dict[str, Any]:
    facts = case.get("facts")
    _require(isinstance(facts, dict) and bool(facts), "facts 必须是非空对象")
    bond = facts.get("bond")
    _require(isinstance(bond, dict), "facts.bond 必须是对象")
    code = _text(bond.get("code"), "facts.bond.code")
    name = _text(bond.get("name"), "facts.bond.name")
    outstanding = _number(
        bond.get("outstanding_cny"), "facts.bond.outstanding_cny", 1_000_000, 100_000_000_000
    )
    conversion = _number(bond.get("conversion_price"), "facts.bond.conversion_price", 0.01, 1000)
    stock = _number(bond.get("stock_price"), "facts.bond.stock_price", 0.01, 1000)
    maturity_raw = _text(bond.get("maturity_date"), "facts.bond.maturity_date")
    try:
        maturity = date.fromisoformat(maturity_raw)
    except ValueError as exc:
        raise FactInputError("facts.bond.maturity_date 必须是 YYYY-MM-DD") from exc
    ratio = stock / conversion
    _require(0.01 <= ratio <= 20, "股票价格/转股价比例超出合理范围")
    _require(isinstance(facts.get("market"), dict), "facts.market 必须是对象")
    market = facts["market"]
    market_source_id = _text(market.get("source_id", "S2"), "market.source_id")
    _require(
        any(source["id"] == market_source_id for source in sources),
        "market.source_id 不在 sources 中",
    )
    window = int(
        _number(market.get("trading_days_window"), "market.trading_days_window", 10, 60)
    )
    _require(window == 30, "当前合成规则只接受 30 个交易日窗口")
    above130 = int(
        _number(market.get("close_above_130_days"), "market.close_above_130_days", 0, 30)
    )
    below80 = int(
        _number(market.get("close_below_80_days"), "market.close_below_80_days", 0, 30)
    )
    below70 = int(
        _number(market.get("close_below_70_days"), "market.close_below_70_days", 0, 30)
    )
    as_of_raw = _text(facts.get("as_of"), "facts.as_of")
    try:
        as_of = date.fromisoformat(as_of_raw)
    except ValueError as exc:
        raise FactInputError("facts.as_of 必须是 YYYY-MM-DD") from exc
    remaining = (maturity - as_of).days
    _require(remaining >= 0, "到期日不能早于数据截止日")
    return {
        "code": code,
        "name": name,
        "outstanding_cny": round(outstanding, 2),
        "outstanding_yi": round(outstanding / 100_000_000, 4),
        "conversion_price": round(conversion, 4),
        "stock_price": round(stock, 4),
        "price_ratio": round(ratio, 6),
        "maturity_date": maturity_raw,
        "as_of": as_of_raw,
        "remaining_days": remaining,
        "market_window": window,
        "market_source_id": market_source_id,
        "close_above_130_days": above130,
        "close_below_80_days": below80,
        "close_below_70_days": below70,
    }


def _clauses(case: dict[str, Any], sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    facts = case["facts"]
    raw = facts.get("clauses")
    _require(isinstance(raw, list) and 2 <= len(raw) <= 10, "facts.clauses 必须是 2-10 条")
    source_ids = {source["id"] for source in sources}
    clauses = []
    seen: set[str] = set()
    known_tags = set(EVENT_LABELS) | {"all"}
    known_elements = set(ELEMENT_LABELS)
    for index, item in enumerate(raw):
        _require(isinstance(item, dict), f"facts.clauses[{index}] 必须是对象")
        clause_id = _text(item.get("clause_id"), f"facts.clauses[{index}].clause_id")
        _require(clause_id not in seen, f"条款 id 重复：{clause_id}")
        seen.add(clause_id)
        title = _text(item.get("title"), f"{clause_id}.title")
        text = _text(item.get("text"), f"{clause_id}.text")
        _require(len(text) <= 1200, f"{clause_id}.text 不能超过 1200 字")
        tags = item.get("event_tags")
        _require(isinstance(tags, list) and bool(tags), f"{clause_id}.event_tags 必须是非空数组")
        normalized_tags = []
        for tag in tags:
            _require(isinstance(tag, str) and tag in known_tags, f"{clause_id} 含未知事件标签")
            if tag not in normalized_tags:
                normalized_tags.append(tag)
        elements = item.get("elements", [])
        _require(isinstance(elements, list), f"{clause_id}.elements 必须是数组")
        normalized_elements = []
        for element in elements:
            _require(
                isinstance(element, str) and element in known_elements,
                f"{clause_id}.elements 含未知要素",
            )
            if element not in normalized_elements:
                normalized_elements.append(element)
        source_id = _text(item.get("source_id"), f"{clause_id}.source_id")
        _require(source_id in source_ids, f"{clause_id} 的 source_id 不在 sources 中")
        clauses.append(
            {
                "clause_id": clause_id,
                "title": title,
                "text": text,
                "event_tags": normalized_tags,
                "elements": normalized_elements,
                "source_id": source_id,
                "generic": "all" in normalized_tags,
            }
        )
    return clauses


def _status(triggered: bool, watch: bool) -> str:
    if triggered:
        return "triggered"
    if watch:
        return "watch"
    return "not_triggered"


def _events(bond: dict[str, Any]) -> list[dict[str, Any]]:
    ratio = bond["price_ratio"]
    forced = _status(
        ratio >= 1.30 and bond["close_above_130_days"] >= 15,
        ratio >= 1.25 or bond["close_above_130_days"] >= 10,
    )
    revision = _status(
        ratio <= 0.80 and bond["close_below_80_days"] >= 15,
        ratio <= 0.85 or bond["close_below_80_days"] >= 10,
    )
    putback = _status(
        ratio <= 0.70 and bond["close_below_70_days"] >= 15,
        ratio <= 0.75 or bond["close_below_70_days"] >= 10,
    )
    remaining = bond["remaining_days"]
    maturity = _status(remaining <= 90, remaining <= 365)
    events = [
        {
            "event_id": "EV_FORCED",
            "label": EVENT_LABELS["EV_FORCED"],
            "status": forced,
            "status_label": STATUS_LABELS[forced],
            "focus_key": "redemption",
            "rule": "连续 30 个交易日中至少 15 日收盘价不低于转股价 130%",
            "observed_days": bond["close_above_130_days"],
            "window_days": bond["market_window"],
            "threshold_ratio": 1.30,
            "required_days": 15,
            "price_ratio": ratio,
            "display": (
                f"{ratio * 100:.1f}% / 阈值 130%；"
                f"{bond['close_above_130_days']}/{bond['market_window']} 日达到阈值"
            ),
            "source_id": bond["market_source_id"],
        },
        {
            "event_id": "EV_REVISION",
            "label": EVENT_LABELS["EV_REVISION"],
            "status": revision,
            "status_label": STATUS_LABELS[revision],
            "focus_key": "revision",
            "rule": "连续 30 个交易日中至少 15 日收盘价低于转股价 80%",
            "observed_days": bond["close_below_80_days"],
            "window_days": bond["market_window"],
            "threshold_ratio": 0.80,
            "required_days": 15,
            "price_ratio": ratio,
            "display": (
                f"{ratio * 100:.1f}% / 阈值 80%；"
                f"{bond['close_below_80_days']}/{bond['market_window']} 日低于阈值"
            ),
            "source_id": bond["market_source_id"],
        },
        {
            "event_id": "EV_PUTBACK",
            "label": EVENT_LABELS["EV_PUTBACK"],
            "status": putback,
            "status_label": STATUS_LABELS[putback],
            "focus_key": "putback",
            "rule": "连续 30 个交易日中至少 15 日收盘价低于转股价 70%",
            "observed_days": bond["close_below_70_days"],
            "window_days": bond["market_window"],
            "threshold_ratio": 0.70,
            "required_days": 15,
            "price_ratio": ratio,
            "display": (
                f"{ratio * 100:.1f}% / 阈值 70%；"
                f"{bond['close_below_70_days']}/{bond['market_window']} 日低于阈值"
            ),
            "source_id": bond["market_source_id"],
        },
        {
            "event_id": "EV_MATURITY",
            "label": EVENT_LABELS["EV_MATURITY"],
            "status": maturity,
            "status_label": STATUS_LABELS[maturity],
            "focus_key": "maturity",
            "rule": "距到期日 365 日内进入观察，90 日内视为已进入兑付安排窗口",
            "remaining_days": remaining,
            "display": f"距到期日 {remaining} 天；到期日 {bond['maturity_date']}",
            "source_id": bond["market_source_id"],
        },
    ]
    return events


def _event_evidence(events: list[dict[str, Any]], source_map: dict[str, dict[str, Any]]):
    evidence = []
    for event in events:
        source = source_map[event["source_id"]]
        evidence.append(
            {
                "ref": f"E:EVENT:{event['event_id']}",
                "kind": "event",
                "event_id": event["event_id"],
                "label": event["label"],
                "display": event["display"],
                "status": event["status"],
                "source_id": source["id"],
                "source_name": source["name"],
                "source_version": source["version"],
            }
        )
    return evidence


def _clause_evidence(clauses: list[dict[str, Any]], source_map: dict[str, dict[str, Any]]):
    evidence = []
    for clause in clauses:
        source = source_map[clause["source_id"]]
        evidence.append(
            {
                "ref": f"E:CLAUSE:{clause['clause_id']}",
                "kind": "clause",
                "clause_id": clause["clause_id"],
                "label": clause["title"],
                "display": clause["text"][:180],
                "elements": clause["elements"],
                "generic": clause["generic"],
                "source_id": source["id"],
                "source_name": source["name"],
                "source_version": source["version"],
            }
        )
    return evidence


def _required_evidence(
    events: list[dict[str, Any]],
    source_id: str,
    source_map: dict[str, dict[str, Any]],
):
    evidence = []
    for event in events:
        required = REQUIRED_ELEMENTS[event["event_id"]]
        evidence.append(
            {
                "ref": f"E:REQUIRED:{event['event_id']}",
                "kind": "required_elements",
                "event_id": event["event_id"],
                "label": event["label"] + "必备要素",
                "display": "、".join(ELEMENT_LABELS[item] for item in required),
                "elements": required,
                "source_id": source_id,
                "source_name": source_map[source_id]["name"],
                "source_version": source_map[source_id]["version"],
            }
        )
    return evidence


def compute_hard_facts(case: dict[str, Any]) -> dict[str, Any]:
    _require(isinstance(case.get("facts"), dict) and case["facts"], "facts 必须是非空对象")
    sources = _sources(case)
    source_map = {source["id"]: source for source in sources}
    bond = _bond(case, sources)
    clauses = _clauses(case, sources)
    events = _events(bond)
    if bond["market_source_id"] not in source_map:
        raise FactInputError("行情统计来源缺失，无法绑定触发证据")
    clause_map = {clause["clause_id"]: clause for clause in clauses}
    event_evidence = _event_evidence(events, source_map)
    clause_evidence = _clause_evidence(clauses, source_map)
    required_evidence = _required_evidence(events, clauses[0]["source_id"], source_map)
    evidence = event_evidence + clause_evidence + required_evidence
    evidence_refs = {item["ref"] for item in evidence}
    pools: dict[str, list[str]] = {}
    for event in events:
        event_id = event["event_id"]
        relevant = [
            clause["clause_id"]
            for clause in clauses
            if event_id in clause["event_tags"] or "all" in clause["event_tags"]
        ]
        pools[event_id] = relevant

    def source_bundle(ids: list[str]) -> list[dict[str, Any]]:
        return [source_map[source_id] for source_id in sorted(set(ids))]

    issues: list[dict[str, Any]] = []
    for event in events:
        if event["status"] == "not_triggered":
            continue
        event_id = event["event_id"]
        pool = pools[event_id]
        specific = [clause_id for clause_id in pool if not clause_map[clause_id]["generic"]]
        generic = [clause_id for clause_id in pool if clause_map[clause_id]["generic"]]
        event_ref = f"E:EVENT:{event_id}"
        required_ref = f"E:REQUIRED:{event_id}"
        if specific:
            clause_refs = [f"E:CLAUSE:{clause_id}" for clause_id in pool]
            refs = [event_ref, required_ref] + clause_refs
            for ref in refs:
                if ref not in evidence_refs:
                    raise FactInputError(f"候选证据缺失：{ref}")
            ids = [event["source_id"]] + [
                clause_map[clause_id]["source_id"] for clause_id in pool
            ]
            issue_id = "MAP_" + event_id.removeprefix("EV_")
            issues.append(
                {
                    "issue_id": issue_id,
                    "kind": "mapping",
                    "title": f"{event['label']}条款映射",
                    "event_id": event_id,
                    "event_label": event["label"],
                    "event_status": event["status"],
                    "event_status_label": event["status_label"],
                    "focus_key": event["focus_key"],
                    "focus_label": FOCUS_LABELS[event["focus_key"]],
                    "clause_pool": pool,
                    "specific_clause_ids": specific,
                    "generic_clause_ids": generic,
                    "clauses": [clause_map[clause_id] for clause_id in pool],
                    "required_elements": REQUIRED_ELEMENTS[event_id],
                    "evidence_refs": refs,
                    "source_ids": sorted(set(ids)),
                    "sources": source_bundle(ids),
                }
            )
        else:
            refs = [event_ref, required_ref] + [f"E:CLAUSE:{clause_id}" for clause_id in generic]
            for ref in refs:
                if ref not in evidence_refs:
                    raise FactInputError(f"候选证据缺失：{ref}")
            ids = [event["source_id"]] + [
                clause_map[clause_id]["source_id"] for clause_id in generic
            ]
            issue_id = "GAP_" + event_id.removeprefix("EV_")
            issues.append(
                {
                    "issue_id": issue_id,
                    "kind": "gap",
                    "title": f"待补条款：{event['label']}",
                    "event_id": event_id,
                    "event_label": event["label"],
                    "event_status": event["status"],
                    "event_status_label": event["status_label"],
                    "focus_key": "gap",
                    "focus_label": FOCUS_LABELS["gap"],
                    "clause_pool": [],
                    "available_generic_clause_ids": generic,
                    "specific_clause_ids": [],
                    "clauses": [clause_map[clause_id] for clause_id in generic],
                    "required_elements": REQUIRED_ELEMENTS[event_id],
                    "missing_elements": REQUIRED_ELEMENTS[event_id],
                    "missing_element_labels": [
                        ELEMENT_LABELS[item] for item in REQUIRED_ELEMENTS[event_id]
                    ],
                    "evidence_refs": refs,
                    "source_ids": sorted(set(ids)),
                    "sources": source_bundle(ids),
                }
            )
    for event in events:
        if event["status"] == "not_triggered":
            continue
        for clause_id in pools[event["event_id"]]:
            clause = clause_map[clause_id]
            if clause["generic"]:
                continue
            missing = [
                element
                for element in REQUIRED_ELEMENTS[event["event_id"]]
                if element not in clause["elements"]
            ]
            if not missing:
                continue
            event_ref = f"E:EVENT:{event['event_id']}"
            clause_ref = f"E:CLAUSE:{clause_id}"
            required_ref = f"E:REQUIRED:{event['event_id']}"
            refs = [event_ref, clause_ref, required_ref]
            for ref in refs:
                if ref not in evidence_refs:
                    raise FactInputError(f"风险候选证据缺失：{ref}")
            ids = [event["source_id"], clause["source_id"]]
            risk_code = RISK_CODES.get(missing[0], missing[0].upper())
            issue_id = f"RISK_{event['event_id'].removeprefix('EV_')}_{risk_code}"
            issues.append(
                {
                    "issue_id": issue_id,
                    "kind": "risk",
                    "title": f"待核实风险：{event['label']} / {clause['title']}",
                    "event_id": event["event_id"],
                    "event_label": event["label"],
                    "event_status": event["status"],
                    "event_status_label": event["status_label"],
                    "focus_key": "verification",
                    "focus_label": FOCUS_LABELS["verification"],
                    "clause_pool": [clause_id],
                    "clause_id": clause_id,
                    "clause_title": clause["title"],
                    "missing_elements": missing,
                    "missing_element_labels": [ELEMENT_LABELS[item] for item in missing],
                    "required_elements": REQUIRED_ELEMENTS[event["event_id"]],
                    "evidence_refs": refs,
                    "source_ids": sorted(set(ids)),
                    "sources": source_bundle(ids),
                    "clauses": [clause],
                }
            )
    issues.sort(
        key=lambda issue: (issue["kind"] != "mapping", issue["event_id"], issue["issue_id"])
    )
    focus = normalize_focus(case.get("user_focus"))
    payload = {
        "schema": "convertible_alert.hard_facts.v1",
        "case_id": _text(case.get("case_id"), "case_id"),
        "issuer": _text(case["facts"].get("issuer", bond["name"]), "facts.issuer"),
        "as_of": bond["as_of"],
        "currency": "CNY",
        "user_focus": focus,
        "focus_points": [
            {"key": key, "label": FOCUS_LABELS[key]} for key in focus
        ],
        "bond": bond,
        "clauses": clauses,
        "events": events,
        "clause_pools": pools,
        "issues": issues,
        "issue_count": len(issues),
        "mapping_issue_count": sum(1 for issue in issues if issue["kind"] == "mapping"),
        "gap_issue_count": sum(1 for issue in issues if issue["kind"] == "gap"),
        "risk_issue_count": sum(1 for issue in issues if issue["kind"] == "risk"),
        "evidence": evidence,
        "evidence_count": len(evidence),
        "sources": sources,
    }
    payload["hard_facts_sha256"] = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return payload


def allowed_numbers(hard_facts: dict[str, Any]) -> set[float]:
    values: set[float] = {
        30.0,
        130.0,
        80.0,
        70.0,
        15.0,
        float(hard_facts["issue_count"]),
        float(hard_facts["evidence_count"]),
        float(len(hard_facts["events"])),
    }
    bond = hard_facts["bond"]
    for key in (
        "outstanding_cny",
        "outstanding_yi",
        "conversion_price",
        "stock_price",
        "price_ratio",
        "remaining_days",
        "market_window",
        "close_above_130_days",
        "close_below_80_days",
        "close_below_70_days",
    ):
        value = float(bond[key])
        values.add(round(value, 4))
        if key == "price_ratio":
            values.add(round(value * 100, 2))
            values.add(round(value * 100, 1))
        if key == "outstanding_cny":
            values.add(round(value / 100_000_000, 2))
    for event in hard_facts["events"]:
        for key in ("threshold_ratio", "required_days", "observed_days", "price_ratio"):
            if key in event:
                value = float(event[key])
                values.add(round(value, 4))
                if key == "threshold_ratio":
                    values.add(round(value * 100, 1))
        if "remaining_days" in event:
            values.add(float(event["remaining_days"]))
    for clause in hard_facts["clauses"]:
        values.add(float(len(clause["elements"])))
    return values


__all__ = [
    "EVENT_LABELS",
    "ELEMENT_LABELS",
    "FOCUS_LABELS",
    "FactInputError",
    "REQUIRED_ELEMENTS",
    "allowed_numbers",
    "compute_hard_facts",
    "normalize_focus",
]
