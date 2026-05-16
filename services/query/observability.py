"""Safe observability helpers for Context Engine proxy responses."""

from __future__ import annotations

from typing import Any, Dict


def _proxy_trace_headers(source_headers: Any) -> Dict[str, str]:
    trace_id = source_headers.get("X-Trace-ID") or source_headers.get("X-Trace-Id")
    return {"X-Trace-ID": trace_id} if trace_id else {}


def _safe_ce_error_code(payload: Any) -> str:
    """Extract a non-sensitive CE error code without assuming one error shape."""
    if not isinstance(payload, dict):
        return "UNKNOWN"
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or payload.get("error_code") or "UNKNOWN")[:80]
    if payload.get("error_code"):
        return str(payload.get("error_code"))[:80]
    if isinstance(error, str) and error:
        return "CE_ERROR"
    return "UNKNOWN"


def _ce_response_counts(payload: Any) -> Dict[str, int]:
    """Return safe, machine-readable CE response counts for observability."""
    if not isinstance(payload, dict):
        return {"source_count": 0, "tool_count": 0, "warning_count": 0}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    return {
        "source_count": len(data.get("sources") or []),
        "tool_count": len(data.get("tools_used") or []),
        "warning_count": len(data.get("execution_warnings") or []),
    }
