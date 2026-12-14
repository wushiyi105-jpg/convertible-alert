"""Bring-your-own-key settings: encrypted at rest, masked on read.

Keys are sealed with a stream derived from a random nonce and a local salt
file; the settings API only ever returns a mask, never the key itself.
"""
from __future__ import annotations

import base64
import hashlib
import os
import sqlite3
from pathlib import Path
from typing import Any

from convertible_alert.domain.model import probe_model

SALT_ENV = "CONVERTIBLE_ALERT_SALT"
ENV_FIELDS = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")


class SettingsError(RuntimeError):
    """Raised when settings cannot be read or written safely."""


def _db_path() -> Path:
    configured = os.getenv("CONVERTIBLE_ALERT_DB", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.cwd() / "data" / "convertible_alert.db"


def _salt() -> bytes:
    configured = os.getenv(SALT_ENV, "").strip()
    if configured:
        return hashlib.sha256(configured.encode("utf-8")).digest()
    path = _db_path().with_name("settings.salt")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes()[:32]
    salt = os.urandom(32)
    path.write_bytes(salt)
    return salt


def _keystream(salt: bytes, nonce: bytes, length: int) -> bytes:
    seed = hashlib.sha256(salt + nonce).digest()
    stream = bytearray()
    counter = 0
    while len(stream) < length:
        stream.extend(hashlib.sha256(seed + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(stream[:length])


def seal(plain: str) -> str:
    salt = _salt()
    nonce = os.urandom(12)
    data = plain.encode("utf-8")
    stream = _keystream(salt, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, stream, strict=False))
    return "v1:" + base64.b64encode(nonce).decode() + ":" + base64.b64encode(cipher).decode()


def unseal(sealed: str) -> str:
    try:
        version, nonce_b64, cipher_b64 = sealed.split(":", 2)
        if version != "v1":
            raise ValueError("未知密文版本")
        nonce = base64.b64decode(nonce_b64, validate=True)
        cipher = base64.b64decode(cipher_b64, validate=True)
    except (ValueError, TypeError) as exc:
        raise SettingsError("密钥密文无法解析") from exc
    stream = _keystream(_salt(), nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream, strict=False)).decode("utf-8")


def mask_key(value: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    tail = clean[-4:] if len(clean) >= 4 else clean
    return "••••" + tail


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            base_url TEXT NOT NULL,
            model TEXT NOT NULL,
            api_key_sealed TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    return connection


def save_settings(base_url: str, model: str, api_key: str) -> dict[str, Any]:
    from datetime import datetime, timezone

    base_url = base_url.strip()
    model = model.strip()
    if not base_url.startswith(("http://", "https://")):
        raise SettingsError("接口地址必须以 http:// 或 https:// 开头")
    if not model:
        raise SettingsError("模型名称不能为空")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect() as connection:
        existing = connection.execute(
            "SELECT api_key_sealed FROM ai_settings WHERE id=1"
        ).fetchone()
        sealed = (
            seal(api_key)
            if api_key.strip()
            else (existing["api_key_sealed"] if existing else "")
        )
        connection.execute(
            """
            INSERT INTO ai_settings (id, base_url, model, api_key_sealed, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              base_url=excluded.base_url,
              model=excluded.model,
              api_key_sealed=excluded.api_key_sealed,
              updated_at=excluded.updated_at
            """,
            (base_url, model, sealed, now),
        )
    return settings_view()


def clear_key() -> dict[str, Any]:
    with _connect() as connection:
        connection.execute("UPDATE ai_settings SET api_key_sealed='' WHERE id=1")
    return settings_view()


def _app_row() -> sqlite3.Row | None:
    with _connect() as connection:
        return connection.execute("SELECT * FROM ai_settings WHERE id=1").fetchone()


def _app_key(row: sqlite3.Row | None) -> str:
    if row is None or not row["api_key_sealed"]:
        return ""
    try:
        return unseal(row["api_key_sealed"])
    except SettingsError:
        return ""


def effective_config() -> dict[str, Any]:
    """Resolve the model configuration used by every runtime call.

    External ``LLM_*`` variables are deliberately never overwritten.  For each
    field, a non-empty external value is an explicit operator override and wins
    over the value saved in the app database; otherwise the app row is used.
    The source of each field is returned so the settings page can label the
    precedence instead of silently showing stale values.
    """
    row = _app_row()
    app_base = row["base_url"].strip() if row is not None else ""
    app_model = row["model"].strip() if row is not None else ""
    app_key = _app_key(row)
    env_base = os.getenv("LLM_BASE_URL", "").strip()
    env_model = os.getenv("LLM_MODEL", "").strip()
    env_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = env_base or app_base
    model = env_model or app_model
    api_key = env_key or app_key
    sources = {
        "base_url_source": "env" if env_base else ("app" if app_base else "none"),
        "model_source": "env" if env_model else ("app" if app_model else "none"),
        "key_source": "env" if env_key else ("app" if app_key else "none"),
    }
    env_fields = [
        name
        for name, value in (
            ("LLM_BASE_URL", env_base),
            ("LLM_MODEL", env_model),
            ("LLM_API_KEY", env_key),
        )
        if value
    ]
    if env_fields and len(env_fields) == 3:
        source = "env"
    elif env_fields:
        source = "mixed"
    elif row is not None:
        source = "app"
    else:
        source = "none"
    return {
        "configured": bool(base_url and model),
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "source": source,
        "env_fields": env_fields,
        "env_priority": bool(env_fields),
        **sources,
    }


def settings_view() -> dict[str, Any]:
    row = _app_row()
    effective = effective_config()
    app_key = _app_key(row)
    return {
        "configured": row is not None,
        "base_url": row["base_url"] if row is not None else "",
        "model": row["model"] if row is not None else "",
        "key_mask": mask_key(app_key) if row is not None else "",
        "updated_at": row["updated_at"] if row is not None else "",
        "effective_configured": effective["configured"],
        "effective_base_url": effective["base_url"],
        "effective_model": effective["model"],
        "effective_key_mask": mask_key(effective["api_key"]) if effective["api_key"] else "",
        "base_url_source": effective["base_url_source"],
        "model_source": effective["model_source"],
        "key_source": effective["key_source"],
        "env_fields": effective["env_fields"],
        "env_priority": effective["env_priority"],
        "source": effective["source"],
    }


def apply_env() -> dict[str, Any]:
    """Compatibility shim: report effective config without mutating os.environ.

    Older builds copied database values into ``LLM_*`` and then could not tell
    an operator-provided value from an app-owned one.  Runtime calls now resolve
    settings on every request through :func:`effective_config`; this function
    therefore deliberately does not write environment variables.
    """
    effective = effective_config()
    return {
        "applied": effective["configured"],
        "reason": "" if effective["configured"] else "未配置运行时模型",
        "source": effective["source"],
        "env_fields": effective["env_fields"],
    }


def probe_saved() -> dict[str, Any]:
    return probe_model()


__all__ = [
    "ENV_FIELDS",
    "SALT_ENV",
    "SettingsError",
    "apply_env",
    "clear_key",
    "effective_config",
    "mask_key",
    "probe_saved",
    "save_settings",
    "seal",
    "settings_view",
    "unseal",
]
