"""
Shared Lambda handler utilities.

Every Lambda handler imports from here instead of duplicating
auth parsing, response building, error handling, and request ID generation.

This is the OmInsights equivalent of Skechway's decorator stack:
  @skx_lambda_response()
  @check_permission([...])
  @logger.inject_lambda_context(correlation_id_path=...)

But adapted for our grouped-Lambda + API Gateway proxy pattern.
"""

import json
import uuid
from typing import Optional, Dict, Any

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


# ── Request ID ────────────────────────────────────────────────────────

def get_request_id(event: dict) -> str:
    """
    Extract or generate a correlation ID for request tracing.

    Priority:
    1. X-Correlation-Id header (if caller provides one)
    2. API Gateway requestContext.requestId
    3. Generate a new UUID
    """
    headers = event.get("headers") or {}
    # Case-insensitive header lookup
    for key in ("X-Correlation-Id", "x-correlation-id", "X-Request-Id", "x-request-id"):
        if headers.get(key):
            return headers[key]

    request_context = event.get("requestContext") or {}
    if request_context.get("requestId"):
        return request_context["requestId"]

    return str(uuid.uuid4())


# ── Auth ──────────────────────────────────────────────────────────────

def authenticate(event: dict, auth_service) -> Optional[Dict[str, Any]]:
    """
    Extract and validate Bearer token from API Gateway event.

    Returns decoded JWT payload or None if invalid/missing.
    """
    headers = event.get("headers") or {}
    auth_header = headers.get("Authorization") or headers.get("authorization", "")

    if not auth_header.startswith("Bearer "):
        return None

    token = auth_header[7:]
    return auth_service.validate_access_token(token)


def require_auth(event: dict, auth_service) -> Dict[str, Any]:
    """
    Authenticate or return 401 response.

    Returns user payload. Raises AuthError if invalid.
    """
    user = authenticate(event, auth_service)
    if not user:
        raise AuthError()
    return user


def require_admin(event: dict, auth_service) -> Dict[str, Any]:
    """
    Authenticate and verify admin role, or return 403.
    """
    user = require_auth(event, auth_service)
    if user.get("role") not in ("admin", "super_admin"):
        raise ForbiddenError()
    return user


def require_business(user: dict) -> str:
    """
    Extract business_id from authenticated user, or return 404.
    """
    bid = user.get("business_id")
    if not bid:
        raise NoBusinessError()
    return bid


# ── Errors ────────────────────────────────────────────────────────────

class AuthError(Exception):
    """Raised when authentication fails."""
    pass


class ForbiddenError(Exception):
    """Raised when user lacks required role."""
    pass


class NoBusinessError(Exception):
    """Raised when user has no registered business."""
    pass


# ── Request Parsing ───────────────────────────────────────────────────

def parse_body(event: dict) -> dict:
    """Parse JSON body from API Gateway event. Returns empty dict on failure."""
    body = event.get("body", "")
    if not body:
        return {}
    if isinstance(body, str):
        try:
            return json.loads(body)
        except (json.JSONDecodeError, TypeError):
            return {}
    return body if isinstance(body, dict) else {}


def get_path_param(event: dict, name: str, fallback_path_segment: str = "") -> str:
    """Extract a path parameter from API Gateway event."""
    pp = event.get("pathParameters") or {}
    if pp.get(name):
        return pp[name]
    # Fallback: extract from path
    if fallback_path_segment and fallback_path_segment in (event.get("path") or ""):
        parts = event["path"].split(f"/{fallback_path_segment}/")
        if len(parts) > 1:
            return parts[-1].split("/")[0]
    return ""


def get_query_params(event: dict) -> dict:
    """Get query string parameters with empty dict fallback."""
    return event.get("queryStringParameters") or {}


# ── Response Building ─────────────────────────────────────────────────

_CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Correlation-Id,X-Internal-Service-Key",
    "Access-Control-Allow-Methods": "GET,POST,PUT,DELETE,OPTIONS",
}


def ok(body: dict, request_id: str = "") -> dict:
    """200 OK response."""
    return response(200, body, request_id)


def created(body: dict, request_id: str = "") -> dict:
    """201 Created response."""
    return response(201, body, request_id)


def response(status_code: int, body: dict, request_id: str = "") -> dict:
    """Build API Gateway proxy response with CORS headers and request ID."""
    headers = dict(_CORS_HEADERS)
    if request_id:
        headers["X-Correlation-Id"] = request_id

    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body, default=str),
    }


def error_response(status_code: int, code: str, message: str, request_id: str = "") -> dict:
    """Build standardized error response. Never leaks internal details."""
    return response(status_code, {
        "success": False,
        "error": {"code": code, "message": message},
    }, request_id)


# ── Handler Wrapper ───────────────────────────────────────────────────

def handle_errors(func):
    """
    Decorator that wraps a Lambda handler with standard error handling.

    Catches AuthError, ForbiddenError, NoBusinessError, ValueError,
    and generic exceptions. Never leaks stack traces to the client.

    Usage:
        @handle_errors
        def handler(event, context):
            ...
    """
    def wrapper(event, context):
        request_id = get_request_id(event)

        try:
            return func(event, context, request_id=request_id)

        except AuthError:
            return error_response(401, "INVALID_TOKEN", "Invalid or expired token", request_id)

        except ForbiddenError:
            return error_response(403, "FORBIDDEN", "Insufficient permissions", request_id)

        except NoBusinessError:
            return error_response(404, "NO_BUSINESS", "You need to register a business first", request_id)

        except _ominsights_exception_types() as e:
            status_code, code, message = _ominsights_error_response_parts(e)
            logger.warning("Domain error", request_id=request_id, error_code=code, error=str(e))
            return error_response(status_code, code, message, request_id)

        except ValueError as e:
            logger.warning("Validation error", request_id=request_id, error=str(e))
            return error_response(400, "VALIDATION_ERROR", str(e), request_id)

        except Exception as e:
            # Log the full error internally but return a safe message to the client
            logger.error("Unhandled error", request_id=request_id, error=str(e),
                         method=event.get("httpMethod"), path=event.get("path"))
            return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred", request_id)

    return wrapper


def _ominsights_exception_types():
    """Import lazily so grouped Lambdas can start even if shared-layer shape changes."""
    try:
        from shared_layer.exceptions import OmInsightsException
        return (OmInsightsException,)
    except Exception:
        return ()


def _ominsights_error_response_parts(exc: Exception) -> tuple[int, str, str]:
    try:
        from shared_layer.exceptions import ErrorCodeRegistry
        status_code = ErrorCodeRegistry.get_http_status(exc)
        code = ErrorCodeRegistry.get_code(exc)
    except Exception:
        status_code = 400
        code = "DOMAIN_ERROR"
    message = getattr(exc, "message", str(exc))
    return status_code, code, message


# ── Service Result Helper ─────────────────────────────────────────────

# Maps service error codes to HTTP status codes
_ERROR_STATUS_MAP = {
    "EMAIL_EXISTS": 409, "PHONE_EXISTS": 409,
    "INVALID_CREDENTIALS": 401, "ACCOUNT_SUSPENDED": 403,
    "INVALID_TOKEN": 401, "INVALID_REFRESH_TOKEN": 401,
    "TOO_MANY_ATTEMPTS": 429, "RATE_LIMITED": 429,
    "OTP_EXPIRED": 400, "INVALID_OTP": 400,
    "INVALID_PASSWORD": 400, "USER_NOT_FOUND": 404,
}


def from_service_result(result: dict, success_code: int = 200, request_id: str = "") -> dict:
    """
    Convert a service result dict to an API Gateway response.

    Services return {"success": True/False, "data": ..., "error": {...}}.
    This maps error codes to HTTP status codes.
    """
    if result.get("success"):
        return response(success_code, result, request_id)

    error = result.get("error", {})
    code = error.get("code", "UNKNOWN")
    status = _ERROR_STATUS_MAP.get(code, 400)
    return response(status, result, request_id)
