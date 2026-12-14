"""Small SQLite store for confirmed clause-event warning sheets."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class StoreError(RuntimeError):
    """Raised for persistence failures."""


def db_path() -> Path:
    configured = os.getenv("CONVERTIBLE_ALERT_DB", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.cwd() / "data" / "convertible_alert.db"


def _schema_sql(table: str = "warnings") -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            input_sha256 TEXT NOT NULL,
            output_sha256 TEXT NOT NULL,
            model_run_id TEXT NOT NULL,
            record_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(case_id, input_sha256, output_sha256)
        )
        """


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(_schema_sql())
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='warnings'"
    ).fetchone()
    sql = (row["sql"] if row is not None else "") or ""
    compact = sql.replace(" ", "").replace("\n", "").replace("\r", "")
    columns = {
        item["name"] for item in connection.execute("PRAGMA table_info(warnings)").fetchall()
    }
    needs_rebuild = "output_sha256" not in columns or (
        "UNIQUE(case_id,input_sha256,output_sha256)" not in compact
    )
    if not needs_rebuild:
        return
    rows = connection.execute("SELECT * FROM warnings").fetchall()
    connection.execute("DROP TABLE IF EXISTS warnings_new")
    connection.execute(_schema_sql("warnings_new"))
    for item in rows:
        record = json.loads(item["record_json"])
        output_sha = (
            record.get("model_run", {}).get("output_sha256")
            or record.get("warning", {}).get("output_sha256")
            or ""
        )
        connection.execute(
            """
            INSERT INTO warnings_new
              (id, case_id, input_sha256, output_sha256, model_run_id,
               record_json, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                item["id"],
                item["case_id"],
                item["input_sha256"],
                output_sha,
                item["model_run_id"],
                item["record_json"],
                item["created_at"],
                item["updated_at"],
            ),
        )
    connection.execute("DROP TABLE warnings")
    connection.execute("ALTER TABLE warnings_new RENAME TO warnings")
    connection.commit()


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    return connection


def save_warning(record: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Insert once by (case_id, input_sha256, output_sha256); return (record, created)."""
    case_id = record["case_id"]
    input_sha = record["input_sha256"]
    output_sha = record["model_run"]["output_sha256"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect() as connection:
        row = connection.execute(
            "SELECT record_json FROM warnings WHERE case_id=? AND input_sha256=? "
            "AND output_sha256=?",
            (case_id, input_sha, output_sha),
        ).fetchone()
        if row is not None:
            return json.loads(row["record_json"]), False
        record_id = str(uuid.uuid4())
        stored = dict(record)
        stored["id"] = record_id
        stored["confirmed_at"] = now
        try:
            connection.execute(
                "INSERT INTO warnings (id, case_id, input_sha256, output_sha256, "
                "model_run_id, record_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    record_id,
                    case_id,
                    input_sha,
                    output_sha,
                    stored["model_run"]["run_id"],
                    json.dumps(stored, ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            row = connection.execute(
                "SELECT record_json FROM warnings WHERE case_id=? AND input_sha256=? "
                "AND output_sha256=?",
                (case_id, input_sha, output_sha),
            ).fetchone()
            if row is None:
                raise StoreError("并发确认冲突且无法读取已有记录") from exc
            return json.loads(row["record_json"]), False
        return stored, True


def get_by_id(record_id: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT record_json FROM warnings WHERE id=?", (record_id,)
        ).fetchone()
    return None if row is None else json.loads(row["record_json"])


def get_by_case(case_id: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT record_json FROM warnings WHERE case_id=? ORDER BY created_at DESC LIMIT 1",
            (case_id,),
        ).fetchone()
    return None if row is None else json.loads(row["record_json"])


def list_by_case(case_id: str) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT record_json FROM warnings WHERE case_id=? ORDER BY created_at DESC",
            (case_id,),
        ).fetchall()
    return [json.loads(row["record_json"]) for row in rows]


def list_recent(limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(100, int(limit)))
    with _connect() as connection:
        rows = connection.execute(
            "SELECT record_json FROM warnings ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [json.loads(row["record_json"]) for row in rows]


def stats() -> dict[str, Any]:
    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total, MAX(created_at) AS latest FROM warnings"
        ).fetchone()
    return {"records": row["total"], "latest": row["latest"]}


__all__ = [
    "StoreError",
    "db_path",
    "get_by_case",
    "get_by_id",
    "list_by_case",
    "list_recent",
    "save_warning",
    "stats",
]
