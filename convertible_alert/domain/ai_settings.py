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


def settings_view() -> dict[str, Any]:
    with _connect() as connection:
        row = connection.execute("SELECT * FROM ai_settings WHERE id=1").fetchone()
    if row is None:
        return {"configured": False, "base_url": "", "model": "", "key_mask": ""}
    return {
        "configured": True,
        "base_url": row["base_url"],
        "model": row["model"],
        "key_mask": mask_key(unseal(row["api_key_sealed"])) if row["api_key_sealed"] else "",
        "updated_at": row["updated_at"],
    }


def apply_env() -> dict[str, Any]:
    """Load saved settings into LLM_* env vars when the process lacks them."""
    with _connect() as connection:
        row = connection.execute("SELECT * FROM ai_settings WHERE id=1").fetchone()
    if row is None:
        return {"applied": False, "reason": "未保存设置"}
    applied = False
    if not os.getenv("LLM_BASE_URL", "").strip():
        os.environ["LLM_BASE_URL"] = row["base_url"]
        applied = True
    if not os.getenv("LLM_MODEL", "").strip():
        os.environ["LLM_MODEL"] = row["model"]
        applied = True
    if row["api_key_sealed"] and not os.getenv("LLM_API_KEY", "").strip():
        try:
            os.environ["LLM_API_KEY"] = unseal(row["api_key_sealed"])
            applied = True
        except SettingsError:
            return {"applied": applied, "reason": "密钥无法解密"}
    return {"applied": applied, "reason": ""}


def probe_saved() -> dict[str, Any]:
    apply_env()
    return probe_model()


__all__ = [
    "SALT_ENV",
    "SettingsError",
    "apply_env",
    "clear_key",
    "mask_key",
    "probe_saved",
    "save_settings",
    "seal",
    "settings_view",
    "unseal",
]
