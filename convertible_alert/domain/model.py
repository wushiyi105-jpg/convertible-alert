"""Runtime OpenAI-compatible clause-event warning call and output guards."""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from convertible_alert.domain.analysis import allowed_numbers

MODEL_TASK = "把公告条款映射到触发事件，识别待补条款和需核实的触发风险"
ARTIFACT_KIND = "条款事件预警单"


class ModelConfigError(ValueError):
    """Raised when the runtime model endpoint is not configured."""


class ModelTransportError(RuntimeError):
    """Raised when the model endpoint cannot be reached or returns non-2xx."""


class ModelOutputError(ValueError):
    """Raised when model output violates schema, references, or numeric guards."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _config() -> dict[str, Any]:
    # Resolve on every call: an app-owned settings save/clear must take effect
    # immediately, while an explicit external LLM_* variable remains an operator
    # override and is never overwritten by the app.
    from convertible_alert.domain.ai_settings import effective_config

    effective = effective_config()
    base_url = effective["base_url"]
    model = effective["model"]
    if not base_url or not model:
        raise ModelConfigError("未配置运行时模型：需要 LLM_BASE_URL 与 LLM_MODEL")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ModelConfigError("LLM_BASE_URL 必须是 http(s) 地址")
    try:
        timeout = float(os.getenv("LLM_TIMEOUT", "45"))
    except ValueError as exc:
        raise ModelConfigError("LLM_TIMEOUT 必须是数值") from exc
    if timeout <= 0:
        raise ModelConfigError("LLM_TIMEOUT 必须大于 0")
    return {
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_key": effective["api_key"],
        "timeout": timeout,
        "host": parsed.netloc,
        "source": effective["source"],
        "env_fields": effective["env_fields"],
        "base_url_source": effective["base_url_source"],
        "model_source": effective["model_source"],
        "key_source": effective["key_source"],
    }


def model_status() -> dict[str, Any]:
    try:
        cfg = _config()
    except ModelConfigError as exc:
        return {"configured": False, "reason": str(exc)}
    return {
        "configured": True,
        "model": cfg["model"],
        "host": cfg["host"],
        "source": cfg["source"],
        "env_fields": cfg["env_fields"],
    }


def _endpoint(base_url: str) -> str:
    if base_url.endswith("/chat/completions"):
        return base_url
    return base_url + "/chat/completions"


def _request_payload(
    hard_facts: dict[str, Any], model: str | None = None
) -> dict[str, Any]:
    system = (
        "你是可转债公告条款事件预警助手，不做投资建议或交易推荐。只允许从 given issues 中"
        "选择要纳入正式预警单的事项；对 mapping 事项必须从该事项 clause_pool 中选择公告条款，"
        "把条款映射到对应触发事件；对 gap/risk 事项不得虚构条款。不得新增 issue、改写公告"
        "文本、触发天数、价格阈值、股价/转股价、规模、到期天数或证据来源。输出严格 JSON："
        "summary（中文，300字以内）、items（3-5项）。每项含 issue_id（必须来自 issues）、"
        "priority（整数1-5，5最重要）、clause_ids（mapping 是非空子集；gap/risk 必须是空数组）、"
        "judgement（说明映射或缺口/风险判断，500字以内）、verification_note（需人工核实的事项，"
        "500字以内）、action（建议的下一步核对动作，300字以内）、source_refs（只能从该 issue 的"
        "source_ids 选取，非空）、evidence_refs（只能从该 issue 的 evidence_refs 选取，非空）。"
        "必须至少选择一项 mapping，并至少选择一项 gap 或 risk；按 priority 从高到低排列。"
        "文本尽量定性；如引用数字，必须逐字来自 hard_facts 的 display/value，不得自行计算。"
        "不要输出 markdown。"
    )
    user = {
        "task": MODEL_TASK,
        "formal_artifact": ARTIFACT_KIND,
        "hard_facts": hard_facts,
        "instructions": (
            "触发条件、价格比例、交易日计数、到期天数与条款必备要素已由硬规则先算；"
            "模型只做条款到事件的映射选择、缺口判断、风险核实与下一步动作说明。"
            "若条款为通用兜底条款，仍需在 verification_note 中提示其不足以替代专用条款。"
        ),
    }
    return {
        "model": model or _config()["model"],
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False, sort_keys=True)},
        ],
    }


def request_payload_sha256(hard_facts: dict[str, Any], model: str) -> str:
    """Recompute the deterministic base-model request digest for confirmation."""
    payload = _request_payload(hard_facts, model)
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _post_json(payload: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "convertible-alert-model-client",
    }
    if cfg["api_key"]:
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    request = urllib.request.Request(
        _endpoint(cfg["base_url"]), data=body, method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise ModelTransportError(f"模型端点 HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelTransportError(f"模型端点不可达: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ModelOutputError("模型端点返回非 JSON") from exc


def _content(response: dict[str, Any]) -> str:
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelOutputError("模型响应缺少 choices[0].message.content") from exc
    if isinstance(content, dict):
        return json.dumps(content, ensure_ascii=False)
    if not isinstance(content, str) or not content.strip():
        raise ModelOutputError("模型 content 为空")
    return content.strip()


def _strip_fence(text: str) -> str:
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


def _tokens(hard_facts: dict[str, Any]) -> set[str]:
    tokens = {source["id"] for source in hard_facts["sources"]}
    tokens.update(event["event_id"] for event in hard_facts["events"])
    tokens.update(clause["clause_id"] for clause in hard_facts["clauses"])
    tokens.update(issue["issue_id"] for issue in hard_facts["issues"])
    tokens.add(hard_facts["bond"]["code"])
    return tokens


def _numeric_values(text: str, hard_facts: dict[str, Any]) -> list[float]:
    clean = text
    for token in sorted(_tokens(hard_facts), key=len, reverse=True):
        clean = clean.replace(token, " ")
    clean = re.sub(r"[A-Za-z]+", " ", clean)
    values = []
    for token in re.findall(r"\d+(?:\.\d+)?", clean):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def _guard_text(text: str, field: str, hard_facts: dict[str, Any]) -> None:
    allowed = allowed_numbers(hard_facts)
    for value in _numeric_values(text, hard_facts):
        if not any(abs(value - allowed_value) <= 0.005 for allowed_value in allowed):
            raise ModelOutputError(f"{field} 含未经硬事实支持的数字: {value}")


def _checked_string(item: dict[str, Any], key: str, limit: int) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ModelOutputError(f"{key} 必须是非空字符串且不超过{limit}字")
    return value.strip()


def _mapping_quality(selected: list[str], issue: dict[str, Any]) -> str:
    specific = [item for item in selected if item in issue["specific_clause_ids"]]
    generic = [item for item in selected if item in issue["generic_clause_ids"]]
    if specific and generic:
        return "mixed"
    if generic:
        return "generic"
    return "specific"


def validate_model_output(output: Any, hard_facts: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise ModelOutputError("模型输出根必须是 JSON 对象")
    summary = output.get("summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 600:
        raise ModelOutputError("summary 必须是非空字符串且不超过 600 字")
    items = output.get("items")
    if not isinstance(items, list) or not (3 <= len(items) <= 5):
        raise ModelOutputError("items 必须是 3-5 项的数组")
    issue_map = {issue["issue_id"]: issue for issue in hard_facts["issues"]}
    selected_ids: set[str] = set()
    selected_focus: set[str] = set()
    mapping_count = 0
    non_mapping_count = 0
    normalized = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ModelOutputError(f"items[{index}] 必须是对象")
        issue_id = item.get("issue_id")
        if not isinstance(issue_id, str) or issue_id not in issue_map:
            raise ModelOutputError(f"items[{index}].issue_id 不在候选事项中: {issue_id!r}")
        if issue_id in selected_ids:
            raise ModelOutputError(f"预警事项重复选择: {issue_id}")
        selected_ids.add(issue_id)
        issue = issue_map[issue_id]
        selected_focus.add(issue["focus_key"])
        priority = item.get("priority")
        if isinstance(priority, bool) or not isinstance(priority, (int, float)):
            raise ModelOutputError(f"{issue_id}.priority 必须是 1-5 的整数")
        priority_int = int(priority)
        if priority_int != priority or not (1 <= priority_int <= 5):
            raise ModelOutputError(f"{issue_id}.priority 超出 1-5 或不是整数")
        clause_ids = item.get("clause_ids")
        if not isinstance(clause_ids, list) or any(
            not isinstance(clause_id, str) for clause_id in clause_ids
        ):
            raise ModelOutputError(f"{issue_id}.clause_ids 必须是字符串数组")
        if len(set(clause_ids)) != len(clause_ids):
            raise ModelOutputError(f"{issue_id}.clause_ids 不能重复")
        if issue["kind"] == "mapping":
            if not clause_ids:
                raise ModelOutputError(f"{issue_id}.clause_ids 对 mapping 事项不能为空")
            if not set(clause_ids).issubset(set(issue["clause_pool"])):
                raise ModelOutputError(f"{issue_id}.clause_ids 含 clause_pool 之外条款")
            mapping_count += 1
        else:
            if clause_ids:
                raise ModelOutputError(f"{issue_id}.clause_ids 对 {issue['kind']} 事项必须为空")
            non_mapping_count += 1
        fields = {}
        limits = {"judgement": 500, "verification_note": 500, "action": 300}
        for key, limit in limits.items():
            fields[key] = _checked_string(item, key, limit)
            _guard_text(fields[key], f"{issue_id}.{key}", hard_facts)
        _guard_text(summary, "summary", hard_facts)
        source_refs = item.get("source_refs")
        if not isinstance(source_refs, list) or not source_refs:
            raise ModelOutputError(f"{issue_id}.source_refs 必须是非空数组")
        if not set(source_refs).issubset(set(issue["source_ids"])):
            raise ModelOutputError(f"{issue_id}.source_refs 含未知来源")
        if len(set(source_refs)) != len(source_refs):
            raise ModelOutputError(f"{issue_id}.source_refs 不能重复")
        refs = item.get("evidence_refs")
        if not isinstance(refs, list) or not refs:
            raise ModelOutputError(f"{issue_id}.evidence_refs 必须是非空数组")
        if not set(refs).issubset(set(issue["evidence_refs"])):
            raise ModelOutputError(f"{issue_id}.evidence_refs 含未知引用")
        if len(set(refs)) != len(refs):
            raise ModelOutputError(f"{issue_id}.evidence_refs 不能重复")
        evidence = [e for e in hard_facts["evidence"] if e["ref"] in refs]
        if len(evidence) != len(refs):
            raise ModelOutputError(f"{issue_id}.evidence_refs 无法回溯")
        evidence_sources = {e["source_id"] for e in evidence}
        if set(source_refs) != evidence_sources:
            raise ModelOutputError(f"{issue_id}.source_refs 必须与所选证据的实际来源一致")
        clause_details = [
            clause for clause in issue["clauses"] if clause["clause_id"] in clause_ids
        ]
        normalized.append(
            {
                "issue_id": issue_id,
                "kind": issue["kind"],
                "title": issue["title"],
                "event_id": issue["event_id"],
                "event_label": issue["event_label"],
                "event_status": issue["event_status"],
                "event_status_label": issue["event_status_label"],
                "focus_key": issue["focus_key"],
                "focus_label": issue["focus_label"],
                "priority": priority_int,
                **fields,
                "clause_ids": clause_ids,
                "affected_clause_id": issue.get("clause_id"),
                "clause_details": clause_details,
                "mapping_quality": _mapping_quality(clause_ids, issue)
                if issue["kind"] == "mapping"
                else None,
                "missing_element_labels": issue.get("missing_element_labels", []),
                "required_elements": issue.get("required_elements", []),
                "source_refs": source_refs,
                "source_details": [
                    source for source in issue["sources"] if source["id"] in source_refs
                ],
                "evidence": evidence,
            }
        )
    focus = set(hard_facts["user_focus"])
    if not (selected_focus & focus):
        raise ModelOutputError("模型未选择任何覆盖用户关注点的事项")
    if mapping_count < 1:
        raise ModelOutputError("模型未选择任何条款映射事项")
    if non_mapping_count < 1:
        raise ModelOutputError("模型未选择任何待补条款或触发风险事项")
    normalized.sort(key=lambda item: (-item["priority"], item["issue_id"]))
    output_sha = hashlib.sha256(
        json.dumps(output, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "summary": summary.strip(),
        "items": normalized,
        "selected_count": len(normalized),
        "issue_count": len(issue_map),
        "deferred_issues": sorted(set(issue_map) - selected_ids),
        "selected_focus": sorted(selected_focus),
        "mapping_count": mapping_count,
        "non_mapping_count": non_mapping_count,
        "output_sha256": output_sha,
    }


def chat_json(messages: list[dict[str, Any]], retries: int = 1) -> tuple[dict[str, Any], str, str]:
    """Send one JSON-mode turn; return (parsed object, request_sha256, host).

    Only transport failures are retried once; malformed JSON is returned to the
    caller as an output error so the plan can be rejected instead of silently
    repaired.
    """
    cfg = _config()
    payload = {
        "model": cfg["model"],
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    request_sha = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    attempts = max(1, retries + 1)
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            response = _post_json(payload, cfg)
            break
        except ModelTransportError as exc:
            last_error = exc
    else:
        raise ModelTransportError(str(last_error))
    raw = _content(response)
    try:
        return json.loads(_strip_fence(raw)), request_sha, cfg["host"]
    except json.JSONDecodeError as exc:
        raise ModelOutputError("模型输出不是合法 JSON") from exc


def probe_model() -> dict[str, Any]:
    """Call the configured endpoint once and report whether JSON came back."""
    try:
        cfg = _config()
    except ModelConfigError as exc:
        return {"configured": False, "ok": False, "reason": str(exc)}
    messages = [
        {"role": "system", "content": "只输出 JSON 对象。"},
        {"role": "user", "content": '{"ping":true}'},
    ]
    try:
        data, _, host = chat_json(messages, retries=0)
    except (ModelTransportError, ModelOutputError) as exc:
        return {
            "configured": True,
            "ok": False,
            "model": cfg["model"],
            "host": cfg["host"],
            "reason": str(exc),
        }
    return {
        "configured": True,
        "ok": True,
        "model": cfg["model"],
        "host": host,
        "sample_keys": sorted(data)[:5],
    }


def request_model_warning(hard_facts: dict[str, Any]) -> dict[str, Any]:
    cfg = _config()
    payload = _request_payload(hard_facts)
    request_sha = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    response = _post_json(payload, cfg)
    raw = _content(response)
    try:
        output = json.loads(_strip_fence(raw))
    except json.JSONDecodeError as exc:
        raise ModelOutputError("模型输出不是合法 JSON") from exc
    validated = validate_model_output(output, hard_facts)
    run = {
        "run_id": str(uuid.uuid4()),
        "provider": "openai-compatible",
        "model": cfg["model"],
        "host": cfg["host"],
        "request_sha256": request_sha,
        "output_sha256": validated["output_sha256"],
        "created_at": now_iso(),
        "temperature": 0,
    }
    return {"model_run": run, "model_output": output, "warning": validated}


__all__ = [
    "ARTIFACT_KIND",
    "MODEL_TASK",
    "ModelConfigError",
    "ModelOutputError",
    "ModelTransportError",
    "chat_json",
    "model_status",
    "now_iso",
    "probe_model",
    "request_model_warning",
    "request_payload_sha256",
    "validate_model_output",
]
