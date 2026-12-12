"""FastAPI entry point: landing, workbench, warning-sheet library, BYOK settings."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from convertible_alert import __version__
from convertible_alert.domain.ai_settings import (
    SettingsError,
    apply_env,
    clear_key,
    probe_saved,
    save_settings,
    settings_view,
)
from convertible_alert.domain.engine import (
    CaseValidationError,
    ModelConfigError,
    ModelOutputError,
    ModelTransportError,
    StoreError,
    artifact_dir,
    build_draft,
    confirm_warning,
    get_warning,
    get_warning_by_id,
    model_status,
    run_agent_warning,
    run_model_warning,
    write_artifacts,
)
from convertible_alert.domain.render import render_markdown
from convertible_alert.domain.store import list_recent, stats

BASE_DIR = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app = FastAPI(title="convertible_alert 转债预警", version=__version__)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

_env_ready = False


@app.middleware("http")
async def _load_saved_settings(request: Request, call_next):
    global _env_ready
    if not _env_ready:
        _env_ready = True
        try:
            apply_env()
        except (SettingsError, OSError):
            pass
    return await call_next(request)


def _sample_text() -> str:
    sample = BASE_DIR.parent / "examples" / "convertible-alert-case.json"
    try:
        return sample.read_text(encoding="utf-8")
    except OSError:
        return "{}"


def _page(request: Request, name: str, **context: Any) -> HTMLResponse:
    base = {"version": __version__, "model_status": model_status()}
    base.update(context)
    return templates.TemplateResponse(request=request, name=name, context=base)


@app.get("/", response_class=HTMLResponse)
def landing(request: Request) -> HTMLResponse:
    return _page(request, "landing.html")


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request) -> HTMLResponse:
    return _page(request, "app_home.html", sample_json=_sample_text())


@app.get("/cases", response_class=HTMLResponse)
def cases(request: Request) -> HTMLResponse:
    records = list_recent(20)
    latest = stats()["latest"]
    return _page(request, "cases.html", records=records, latest=latest)


@app.get("/cases/{case_id}", response_class=HTMLResponse)
def case_detail(request: Request, case_id: str) -> HTMLResponse:
    record = get_warning(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail="未找到已确认预警单")
    return _page(request, "case_detail.html", record=record)


@app.get("/assistant", response_class=HTMLResponse)
def assistant(request: Request) -> HTMLResponse:
    return _page(request, "assistant.html", sample_json=_sample_text())


@app.get("/settings/ai", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return _page(request, "settings_ai.html")


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request) -> HTMLResponse:
    return _page(request, "help.html")


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": __version__,
        "artifact_kind": "条款事件预警单",
        "model": model_status(),
    }


@app.post("/api/intake")
@app.post("/intake")
def intake(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    """Return deterministic event facts and candidates only; no model is called."""
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _model_error(exc: Exception) -> HTTPException:
    if isinstance(exc, CaseValidationError):
        return HTTPException(status_code=422, detail=f"输入无效：{exc}")
    if isinstance(exc, ModelConfigError):
        return HTTPException(status_code=503, detail=f"模型未配置：{exc}")
    if isinstance(exc, ModelTransportError):
        return HTTPException(status_code=502, detail=f"模型端点失败：{exc}")
    return HTTPException(status_code=422, detail=f"模型输出未通过校验：{exc}")


@app.post("/api/warn")
def api_warn(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return run_model_warning(case)
    except (
        CaseValidationError,
        ModelConfigError,
        ModelTransportError,
        ModelOutputError,
    ) as exc:
        raise _model_error(exc) from exc


@app.post("/api/agent")
def api_agent(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return run_agent_warning(case)
    except (
        CaseValidationError,
        ModelConfigError,
        ModelTransportError,
        ModelOutputError,
    ) as exc:
        raise _model_error(exc) from exc


@app.post("/api/confirm")
def api_confirm(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    document = payload.get("review")
    if not isinstance(document, dict):
        raise HTTPException(status_code=422, detail="请求体需要 review 对象")
    try:
        record, created = confirm_warning(document)
    except ModelOutputError as exc:
        raise HTTPException(status_code=422, detail=f"确认校验失败：{exc}") from exc
    except StoreError as exc:
        raise HTTPException(status_code=500, detail=f"保存失败：{exc}") from exc
    artifacts = write_artifacts(record, artifact_dir())
    return {
        "id": record["id"],
        "case_id": record["case_id"],
        "status": record["status"],
        "created": created,
        "review": record,
        "json_url": f"/download/{record['id']}.json",
        "markdown_url": f"/download/{record['id']}.md",
        "artifacts": [str(path) for path in artifacts],
    }


@app.get("/api/warnings/{case_id}")
def api_warning_history(case_id: str) -> dict[str, Any]:
    record = get_warning(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail="未找到已确认预警单")
    return record


@app.get("/api/cases")
def api_cases(limit: int = 20) -> dict[str, Any]:
    return {"records": list_recent(limit), "stats": stats()}


@app.get("/api/stats")
def api_stats() -> dict[str, Any]:
    current = stats()
    current["model"] = model_status()
    return current


@app.get("/api/settings")
def api_settings() -> dict[str, Any]:
    view = settings_view()
    view["env_ready"] = bool(model_status().get("configured"))
    return view


@app.post("/api/settings")
def api_settings_save(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        view = save_settings(
            str(payload.get("base_url", "")),
            str(payload.get("model", "")),
            str(payload.get("api_key", "")),
        )
    except SettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    global _env_ready
    _env_ready = True
    apply_env()
    view["env_ready"] = bool(model_status().get("configured"))
    return view


@app.post("/api/settings/probe")
def api_settings_probe() -> dict[str, Any]:
    return probe_saved()


@app.post("/api/settings/clear")
def api_settings_clear() -> dict[str, Any]:
    view = clear_key()
    view["env_ready"] = bool(model_status().get("configured"))
    return view


def _download(record_id: str, suffix: str) -> Response:
    record = get_warning_by_id(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="未找到已确认预警单")
    safe_case = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in record["case_id"])[:80]
    filename = f"{safe_case}-条款事件预警单.{suffix}"
    ascii_case = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_"
        for ch in record["case_id"]
    )[:80] or "case"
    ascii_filename = f"{ascii_case}-clause-warning.{suffix}"
    if suffix == "json":
        body = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        media = "application/json; charset=utf-8"
    else:
        body = render_markdown(record)
        media = "text/markdown; charset=utf-8"
    return Response(
        content=body,
        media_type=media,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_filename}"; '
                f"filename*=UTF-8''{quote(filename, safe='')}"
            )
        },
    )


@app.get("/download/{record_id}.json")
def download_json(record_id: str) -> Response:
    return _download(record_id, "json")


@app.get("/download/{record_id}.md")
def download_markdown(record_id: str) -> Response:
    return _download(record_id, "md")
