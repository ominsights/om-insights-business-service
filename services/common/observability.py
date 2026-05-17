"""Small helpers for production-safe observability fields."""

from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from time import perf_counter
from typing import Any


def log_fingerprint(value: Any, *, length: int = 12) -> str | None:
    """Return a stable short hash for correlating sensitive values in logs."""
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    bounded_length = max(1, min(int(length), 64))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:bounded_length]


def duration_ms(started_at: float) -> int:
    """Return elapsed milliseconds from a perf_counter start."""
    return int(max((perf_counter() - started_at) * 1000, 0))


def safe_filename_fields(filename: Any) -> dict[str, Any]:
    """Return filename observability fields without logging the raw name."""
    if filename is None:
        return {"filename_present": False}
    text = str(filename)
    if not text:
        return {"filename_present": False}
    extension = PurePosixPath(text.replace("\\", "/")).suffix.lower().lstrip(".") or None
    if extension and len(extension) > 16:
        extension = None
    return {
        "filename_present": True,
        "filename_hash": log_fingerprint(text),
        "filename_ext": extension,
        "filename_length": len(text),
    }


def safe_storage_key_fields(storage_key: Any, *, prefix: str = "storage_key") -> dict[str, Any]:
    """Return storage-key fields without logging full object paths."""
    if storage_key is None:
        return {f"{prefix}_present": False}
    text = str(storage_key)
    if not text:
        return {f"{prefix}_present": False}
    parts = [part for part in text.split("/") if part]
    extension = PurePosixPath(text).suffix.lower().lstrip(".") or None
    if extension and len(extension) > 16:
        extension = None
    return {
        f"{prefix}_present": True,
        f"{prefix}_hash": log_fingerprint(text),
        f"{prefix}_top_level": parts[0] if parts else None,
        f"{prefix}_depth": len(parts),
        f"{prefix}_ext": extension,
    }
