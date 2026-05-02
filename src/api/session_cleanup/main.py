"""
Lambda handler for scheduled empty chat-session cleanup.

EventBridge invokes this handler directly. For manual HTTP invocation, admin
auth is required and the same ChatSessionService path is used.
"""

from src.api._shared import (
    handle_errors,
    require_admin,
    get_query_params,
    ok,
)


@handle_errors
def handler(event, context, request_id=""):
    from container import get_container
    from exceptions import register_business_exceptions

    register_business_exceptions()
    c = get_container()

    is_http = bool(event.get("httpMethod"))
    if is_http:
        require_admin(event, c.auth_service)

    qp = get_query_params(event) if is_http else {}
    detail = event.get("detail") or {}

    max_delete = _bounded_int(qp.get("max_delete") or detail.get("max_delete"), default=500, minimum=1, maximum=1000)
    older_than_hours = _bounded_int(
        qp.get("older_than_hours") or detail.get("older_than_hours"),
        default=24,
        minimum=1,
        maximum=24 * 30,
    )

    # Scheduled EventBridge events clean all tenants. Tenant-scoped cleanup
    # is only allowed via the authenticated admin HTTP path.
    if is_http:
        business_id = qp.get("business_id")
    else:
        business_id = None
        if detail.get("business_id"):
            from shared_layer.logging import StructuredLogger
            _logger = StructuredLogger.get_logger("business-service")
            _logger.warning(
                "Ignoring business_id from EventBridge detail — scheduled cleanup runs cross-tenant",
                ignored_business_id_hash=_hash_id(detail.get("business_id")),
            )

    result = c.chat_session_service.cleanup_empty_sessions(
        max_delete=max_delete,
        older_than_hours=older_than_hours,
        business_id=business_id,
    )
    return ok({"success": True, **result}, request_id)


def _bounded_int(value, *, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return min(max(parsed, minimum), maximum)


def _hash_id(value) -> str:
    import hashlib
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:12]
