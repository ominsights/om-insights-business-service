"""
AWS Lambda entrypoint for the FastAPI application.
"""

from mangum import Mangum

from app import app


_asgi_handler = Mangum(app)


def handler(event, context):
	"""Dispatch scheduled jobs before falling back to the FastAPI ASGI app."""
	if event.get("source") == "aws.events" and (event.get("detail") or {}).get("job") == "chat_session_cleanup":
		from container import get_container
		from exceptions import register_business_exceptions

		register_business_exceptions()
		detail = event.get("detail") or {}
		max_delete = _bounded_int(detail.get("max_delete"), default=500, minimum=1, maximum=1000)
		older_than_hours = _bounded_int(detail.get("older_than_hours"), default=24, minimum=1, maximum=24 * 30)
		if detail.get("business_id"):
			from shared_layer.logging import StructuredLogger

			logger = StructuredLogger.get_logger("business-service")
			logger.warning(
				"Ignoring business_id from EventBridge detail — scheduled cleanup runs cross-tenant",
				ignored_business_id_hash=_hash_id(detail.get("business_id")),
			)
		return get_container().chat_session_service.cleanup_empty_sessions(
			max_delete=max_delete,
			older_than_hours=older_than_hours,
			business_id=None,
		)
	return _asgi_handler(event, context)


def _bounded_int(value, *, default: int, minimum: int, maximum: int) -> int:
	try:
		parsed = int(value)
	except (TypeError, ValueError):
		parsed = default
	return min(max(parsed, minimum), maximum)


def _hash_id(value) -> str:
	import hashlib
	return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:12]
