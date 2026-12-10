"""Markdown export for a confirmed clause-event warning sheet."""
from __future__ import annotations

from typing import Any

KIND_LABELS = {
    "mapping": "条款映射",
    "gap": "待补条款",
    "risk": "待核实风险",
}


def _clause_line(clause: dict[str, Any]) -> str:
    return f"`{clause['clause_id']}` **{clause['title']}**：{clause['text']}"


def render_markdown(record: dict[str, Any]) -> str:
    warning = record["warning"]
    hard = record["hard_facts"]
    bond = hard["bond"]
    lines = [
        f"# 条款事件预警单 · {record['case_id']}",
        "",
        f"- 状态：已确认（`{record['status']}`）",
        f"- 发行人：{hard['issuer']}；转债：`{bond['code']}` {bond['name']}",
        f"- 数据截止：{hard['as_of']}；到期日：{bond['maturity_date']}；"
        f"剩余 {bond['remaining_days']} 天",
        f"- 输入 SHA-256：`{record['input_sha256']}`",
        f"- 硬事实 SHA-256：`{hard['hard_facts_sha256']}`",
        f"- 模型：`{record['model_run']['model']}`",
        f"- 模型 run：`{record['model_run']['run_id']}`",
        f"- 模型输出 SHA-256：`{record['model_run']['output_sha256']}`",
        f"- 确认时间：{record['confirmed_at']}",
        "",
        "## 预警摘要",
        "",
        warning["summary"],
        "",
        "用户关注点：" + "、".join(point["label"] for point in hard["focus_points"]) + "。",
        "",
        f"共选择 {warning['selected_count']} / {warning['issue_count']} 项候选事项，"
        f"其中条款映射 {warning['mapping_count']} 项、"
        f"待补或风险 {warning['non_mapping_count']} 项；"
        "未选择项列在文末，供人工决定是否补充。",
        "",
        "## 转债与触发事件硬事实",
        "",
        "| 项目 | 数值 |",
        "| --- | --- |",
        f"| 存量规模 | {bond['outstanding_yi']:.2f} 亿元 |",
        f"| 转股价 / 正股价 | {bond['conversion_price']:.2f} / {bond['stock_price']:.2f} 元 |",
        f"| 股价/转股价 | {bond['price_ratio'] * 100:.2f}% |",
        "",
        "| 触发事件 | 状态 | 规则与观测 |",
        "| --- | --- | --- |",
    ]
    for event in hard["events"]:
        lines.append(
            f"| {event['label']} | {event['status_label']} | {event['rule']}；{event['display']} |"
        )
    lines.extend(
        [
            "",
            "## 公告条款",
            "",
            "| 条款 | 标题 | 要素 | 来源 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for clause in hard["clauses"]:
        source = next(item for item in hard["sources"] if item["id"] == clause["source_id"])
        lines.append(
            f"| `{clause['clause_id']}` | {clause['title']} | "
            f"{'、'.join(clause['elements']) or '通用兜底'} | "
            f"{source['name']} / {source['version']} |"
        )
    lines.extend(["", "## 按优先级排序的预警事项", ""])
    for index, item in enumerate(warning["items"], start=1):
        lines.extend(
            [
                f"### {index}. {item['title']}（{KIND_LABELS[item['kind']]}，"
                f"优先级 {item['priority']}/5）",
                "",
                f"- 事项编号：`{item['issue_id']}`；事件：`{item['event_id']}` "
                f"{item['event_label']}（{item['event_status_label']}）",
            ]
        )
        if item["kind"] == "mapping":
            lines.append(
                f"- 映射质量：{item['mapping_quality']}；"
                f"条款：{'、'.join(f'`{clause_id}`' for clause_id in item['clause_ids'])}"
            )
            for clause in item["clause_details"]:
                lines.append(f"  - {_clause_line(clause)}")
        elif item["kind"] == "gap":
            lines.append(
                "- 缺口要素：" + "、".join(item.get("missing_element_labels", []))
            )
        else:
            lines.append(
                f"- 涉及条款：`{item.get('affected_clause_id') or '见候选事项'}`；"
                "待核实要素：" + "、".join(item.get("missing_element_labels", []))
            )
        lines.extend(
            [
                f"- 模型判断：{item['judgement']}",
                f"- 需核实：{item['verification_note']}",
                f"- 建议动作：{item['action']}",
                "- 证据：",
            ]
        )
        for evidence in item["evidence"]:
            lines.append(
                f"  - `{evidence['ref']}` {evidence['label']}：{evidence['display']}"
                f"（{evidence['source_name']} / {evidence['source_version']}）"
            )
        lines.append("")
    if warning.get("deferred_issues"):
        lines.extend(
            [
                "## 模型未选择但规则生成的候选事项",
                "",
                ", ".join(f"`{item}`" for item in warning["deferred_issues"]),
                "",
                "未选择不等于已排除；如人工需要，可要求模型补充说明或修改来源后重跑。",
                "",
            ]
        )
    lines.extend(
        [
            "## 边界",
            "",
            "- 价格阈值、交易日计数、剩余期限、条款必备要素和候选事项由硬规则先算；"
            "模型只做条款映射选择、缺口判断、风险核实说明和下一步动作。",
            "- 本结果基于合成或用户提供的授权数据，只做单品种条款事件预警，"
            "不构成投资建议、交易建议或法律意见。",
            "- 公告原文、募集说明书和交易所规则应以正式版本为准；未注明来源与截止日的数据"
            "不得直接用于真实决策。",
            "",
        ]
    )
    return "\n".join(lines)
