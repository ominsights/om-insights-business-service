"""EventBridge entrypoint for scheduled empty chat-session cleanup.

EventBridge emits this on the configured schedule in the CDK stack. The handler
is deliberately cross-tenant and bounded: it deletes at most the requested
batch size, defaults to 500, and only targets empty sessions older than the
configured age window.
"""

from lambda_handlers.utils import bounded_int, hash_id


def handler(event, context):
    """Run the bounded cross-tenant empty-session cleanup job."""
    from container import get_container
    from exceptions import register_business_exceptions

    register_business_exceptions()
    detail = event.get("detail") or {}
    max_delete = bounded_int(
        detail.get("max_delete"), default=500, minimum=1, maximum=1000
    )
    older_than_hours = bounded_int(
        detail.get("older_than_hours"), default=24, minimum=1, maximum=24 * 30
    )
    if detail.get("business_id"):
        from shared_layer.logging import StructuredLogger

        logger = StructuredLogger.get_logger("business-service")
        logger.warning(
            "Ignoring business_id from EventBridge detail - scheduled cleanup runs cross-tenant",
            ignored_business_id_hash=hash_id(detail.get("business_id")),
        )
    return get_container().chat_session_service.cleanup_empty_sessions(
        max_delete=max_delete,
        older_than_hours=older_than_hours,
        business_id=None,
    )
