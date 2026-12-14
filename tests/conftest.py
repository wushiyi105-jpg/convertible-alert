"""Shared synthetic OpenAI-compatible endpoint for convertible_alert tests."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest


def valid_model_output() -> dict[str, Any]:
    return {
        "summary": "下修触发已成立，到期兑付条款存在缺口，回售价格要素需要人工核实。",
        "items": [
            {
                "issue_id": "MAP_REVISION",
                "priority": 5,
                "clause_ids": ["C2"],
                "judgement": "下修事件已触发，下修条款给出了触发窗口和价格条件，应纳入正式映射。",
                "verification_note": (
                    "还需核对董事会决议程序是否已启动，以及是否存在暂停下修的安排。"
                ),
                "action": "调取董事会决议、公告和最近交易记录，核对下修程序。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_REVISION",
                    "E:CLAUSE:C2",
                    "E:CLAUSE:C5",
                    "E:REQUIRED:EV_REVISION",
                ],
            },
            {
                "issue_id": "GAP_MATURITY",
                "priority": 4,
                "clause_ids": [],
                "judgement": (
                    "到期观察期内没有专用到期兑付条款，"
                    "通用兜底条款不足以覆盖兑付和摘牌安排。"
                ),
                "verification_note": "需向发行人或受托管理人核实到期兑付、资金安排和摘牌流程。",
                "action": "补充到期兑付专条并在正式披露前完成复核。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_MATURITY",
                    "E:CLAUSE:C5",
                    "E:REQUIRED:EV_MATURITY",
                ],
            },
            {
                "issue_id": "RISK_PUTBACK_PRICE",
                "priority": 3,
                "clause_ids": [],
                "judgement": (
                    "回售条款已进入观察，但回售价格要素未在条款中出现，"
                    "触发后的金额无法由现有材料核实。"
                ),
                "verification_note": (
                    "需核对回售价格、利息计算和回售申报期限，"
                    "避免把观察状态当成已触发。"
                ),
                "action": "向发行人索取完整回售条款并复核价格计算。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_PUTBACK",
                    "E:CLAUSE:C3",
                    "E:REQUIRED:EV_PUTBACK",
                ],
            },
            {
                "issue_id": "MAP_PUTBACK",
                "priority": 2,
                "clause_ids": ["C3"],
                "judgement": (
                    "回售事件处于观察状态，现有回售条款与事件对应，"
                    "但执行前仍需补齐价格信息。"
                ),
                "verification_note": "观察状态不代表已经触发，需继续跟踪交易日计数和价格条件。",
                "action": "保持观察并设置触发日复核。",
                "source_refs": ["S1", "S2"],
                "evidence_refs": [
                    "E:EVENT:EV_PUTBACK",
                    "E:CLAUSE:C3",
                    "E:CLAUSE:C5",
                    "E:REQUIRED:EV_PUTBACK",
                ],
            },
        ],
    }


def valid_model_output_b() -> dict[str, Any]:
    """A second legal final for the same input, with a different selection."""
    output = valid_model_output()
    output["summary"] = "下修触发已成立，到期兑付条款存在缺口；本次不纳入回售映射，先核实价格要素。"
    output["items"] = output["items"][:3]
    output["items"][0]["verification_note"] = "先核对董事会决议与下修公告的生效条件。"
    output["items"][1]["verification_note"] = "到期兑付缺专条，需补充兑付与摘牌安排。"
    return output


class ModelHandler(BaseHTTPRequestHandler):
    server: SyntheticModelServer

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw": raw.decode("utf-8", "replace")}
        self.server.last_request = parsed
        self.server.requests.append(parsed)
        self.server.auth_headers.append(self.headers.get("Authorization", ""))
        if self.server.forced_status != 200:
            body = b'{"error":"synthetic failure"}'
            self.send_response(self.server.forced_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.server.responses:
            content = self.server.responses.pop(0)
        else:
            content = self.server.content
        self.server.replies.append(content)
        body = json.dumps(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"total_tokens": 7},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class SyntheticModelServer(ThreadingHTTPServer):
    content: str
    forced_status: int
    last_request: dict[str, Any]
    responses: list[str]
    requests: list[dict[str, Any]]
    replies: list[str]
    auth_headers: list[str]


@pytest.fixture()
def model_endpoint(monkeypatch: pytest.MonkeyPatch) -> SyntheticModelServer:
    output = json.dumps(valid_model_output(), ensure_ascii=False)
    server = SyntheticModelServer(("127.0.0.1", 0), ModelHandler)
    server.content = output
    server.forced_status = 200
    server.last_request = {}
    server.responses = []
    server.requests = []
    server.replies = []
    server.auth_headers = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("LLM_MODEL", "synthetic-model")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-key")
    monkeypatch.setenv("LLM_TIMEOUT", "5")
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=2)
