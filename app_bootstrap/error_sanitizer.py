"""
Safe FastAPI error response helpers.

This module belongs to app bootstrap because it defines the global HTTP error
boundary used by `app_bootstrap.exceptions`. Route packages should raise typed
HTTP/business exceptions and let this boundary shape sanitized, UI-compatible
responses.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from shared_layer.exceptions import CentralizedExceptionHandler, ErrorCodeRegistry
from starlette.exceptions import HTTPException as StarletteHTTPException

DEFAULT_SAFE_MESSAGE = "Something went wrong. Please try again."
MAX_SAFE_MESSAGE_LENGTH = 220
RECOVERY_DETAIL_KEYS = {"session_id", "active_context", "scope_revision"}

_UNSAFE_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"traceback \(most recent call last\)",
        r"\bfile \"[^\"]+\", line \d+",
        r"\bat\s+\w+[.\w]*\(",
        r"\.py:\d+",
        r"\.ts:\d+",
        r"/var/task",
        r"/opt/python",
        r"/users/[^/\s]+/",
        r"arn:aws[a-z-]*:[^\s]+",
        r"mongodb(?:\+srv)?://[^\s]+",
        r"redis://[^\s]+",
        r"postgres(?:ql)?://[^\s]+",
        r"mysql://[^\s]+",
        r"server selection timeout",
        r"pymongo",
        r"boto3",
        r"botocore",
        r"localhost:\d+",
        r"127\.0\.0\.1:\d+",
        r"\b(?:password|secret|api[_-]?key|token|credential)\b\s*[:=]",
        r"AKIA[0-9A-Z]{16}",
    )
]


def sanitize_error_message(raw: Any, *, default: str = DEFAULT_SAFE_MESSAGE) -> str:
    """Return a short user-facing error message with internals stripped."""
    if not isinstance(raw, str):
        return default
    message = " ".join(raw.strip().split())
    if not message:
        return default
    if any(pattern.search(message) for pattern in _UNSAFE_PATTERNS):
        return default
    if len(message) > MAX_SAFE_MESSAGE_LENGTH:
        return f"{message[:MAX_SAFE_MESSAGE_LENGTH].rstrip()}..."
    return message


def sanitize_error_code(raw: Any, *, default: str = "INTERNAL_ERROR") -> str:
    """Return a stable, non-secret error code."""
    if not isinstance(raw, str) or not raw.strip():
        return default
    code = re.sub(r"[^A-Za-z0-9_-]", "_", raw.strip())
    return code[:80] or default


def sanitize_error_details(value: Any) -> Any:
    """Sanitize optional detail payloads without exposing internal strings."""
    if value is None:
        return None
    if isinstance(value, str):
        return sanitize_error_message(value, default="[redacted]")
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            safe_key = sanitize_error_code(key, default="field").lower()
            safe[safe_key] = sanitize_error_details(item)
        return safe
    if isinstance(value, list):
        return [sanitize_error_details(item) for item in value[:25]]
    if isinstance(value, (bool, int, float)):
        return value
    return "[redacted]"


def build_error_body(
    code: Any,
    message: Any,
    *,
    trace_id: Optional[str] = None,
    details: Any = None,
) -> dict[str, Any]:
    """Build the Business Service UI-compatible error envelope."""
    safe_message = sanitize_error_message(message)
    safe_code = sanitize_error_code(code)
    body: dict[str, Any] = {
        "success": False,
        "data": None,
        "message": safe_message,
        "error": {
            "code": safe_code,
            "message": safe_message,
        },
    }
    if trace_id:
        body["trace_id"] = sanitize_error_message(trace_id, default="unknown")
    safe_details = sanitize_error_details(details)
    if safe_details:
        body["error"]["details"] = safe_details
    return body


def _details_with_recovery_fields(details: Any, detail: dict[str, Any]) -> Any:
    recovery = {key: detail[key] for key in RECOVERY_DETAIL_KEYS if key in detail}
    if not recovery:
        return details
    if isinstance(details, dict):
        return {**details, **recovery}
    if details is not None:
        return {"details": details, **recovery}
    return recovery


def response_from_http_exception(exc: StarletteHTTPException, request: Request) -> JSONResponse:
    """Convert a FastAPI HTTPException to the sanitized BS envelope."""
    detail = exc.detail
    code: Any = "HTTP_ERROR"
    message: Any = None
    details: Any = None
    if isinstance(detail, dict):
        code = detail.get("code") or detail.get("error_code") or detail.get("error") or code
        message = detail.get("message") or detail.get("detail") or detail.get("error")
        details = _details_with_recovery_fields(detail.get("details"), detail)
    elif isinstance(detail, str):
        message = detail
    else:
        message = getattr(exc, "detail", None)
    trace_id = _trace_id_from_request(request)
    return JSONResponse(
        status_code=exc.status_code,
        content=build_error_body(code, message, trace_id=trace_id, details=details),
        headers=getattr(exc, "headers", None),
    )


def response_from_request_validation_error(exc: RequestValidationError, request: Request) -> JSONResponse:
    """Return Pydantic/FastAPI validation errors without echoing submitted values."""
    return JSONResponse(
        status_code=422,
        content=build_error_body(
            "VALIDATION_ERROR",
            "Please check the submitted fields and try again",
            trace_id=_trace_id_from_request(request),
        ),
    )


class SafeBusinessExceptionHandler(CentralizedExceptionHandler):
    """Centralized handler that preserves the BS envelope and sanitizes output."""

    def handle(
        self,
        exception: Exception,
        request: Optional[Request] = None,
        trace_id: Optional[str] = None,
        debug: Optional[bool] = None,
    ) -> JSONResponse:
        resolved_trace_id = trace_id or _trace_id_from_request(request)
        error_code = ErrorCodeRegistry.get_code(exception)
        http_status = ErrorCodeRegistry.get_http_status(exception)
        message = getattr(exception, "message", str(exception))
        details = getattr(exception, "details", None)
        body = build_error_body(error_code, message, trace_id=resolved_trace_id, details=details)
        self._log_sanitized_exception(exception, request, http_status, body)
        return JSONResponse(status_code=http_status, content=body)

    def _log_sanitized_exception(
        self,
        exception: Exception,
        request: Optional[Request],
        http_status: int,
        body: dict[str, Any],
    ) -> None:
        log_data: dict[str, Any] = {
            "status_code": http_status,
            "error_code": body["error"]["code"],
            "client_message": body["message"],
            "trace_id": body.get("trace_id"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if request:
            log_data["endpoint"] = str(request.url.path)
            log_data["method"] = request.method
        try:
            log_method = "error" if http_status >= 500 else "warning"
            if self._structured_logger:
                getattr(self._structured_logger, log_method)("Exception handled", exc_info=exception, **log_data)
            elif self.logger:
                getattr(self.logger, log_method)("Exception handled", exc_info=exception, extra=log_data)
        except Exception:
            pass


def _trace_id_from_request(request: Optional[Request]) -> str:
    if not request:
        return "unknown"
    state_trace_id = getattr(request.state, "trace_id", None)
    if state_trace_id:
        return str(state_trace_id)
    for header_name in ("X-Trace-ID", "X-Request-ID", "X-Correlation-ID"):
        header_value = request.headers.get(header_name)
        if header_value:
            return header_value
    return "unknown"
