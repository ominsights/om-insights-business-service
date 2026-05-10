"""
AWS Lambda entrypoint for the FastAPI application.
"""

import json

from mangum import Mangum

from app import app


_asgi_handler = Mangum(app)


def handler(event, context):
	"""Dispatch scheduled jobs before falling back to the FastAPI ASGI app."""
	if _is_sqs_event(event):
		return _handle_sqs_event(event)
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


def _is_sqs_event(event) -> bool:
	records = event.get("Records") if isinstance(event, dict) else None
	return bool(
		isinstance(records, list)
		and records
		and all((record.get("eventSource") or record.get("EventSource")) == "aws:sqs" for record in records)
	)


def _handle_sqs_event(event):
	from api.verticals.legal.dependencies import get_legal_container
	from exceptions import register_business_exceptions
	from shared_layer.logging import StructuredLogger

	register_business_exceptions()
	logger = StructuredLogger.get_logger("business-service")
	failures = []
	order_pdf_service = get_legal_container().order_pdf_service

	for record in event.get("Records") or []:
		message_id = record.get("messageId") or record.get("messageID")
		try:
			body = json.loads(record.get("body") or "{}")
		except json.JSONDecodeError as exc:
			logger.warning(
				"Rejecting malformed SQS message",
				component="lambda-handler",
				operation="handle_sqs_event",
				message_id=message_id,
				error=str(exc),
			)
			if message_id:
				failures.append({"itemIdentifier": message_id})
			continue
		if not isinstance(body, dict):
			logger.warning(
				"Rejecting non-object SQS message",
				component="lambda-handler",
				operation="handle_sqs_event",
				message_id=message_id,
			)
			if message_id:
				failures.append({"itemIdentifier": message_id})
			continue
		if body.get("action") != "download_legal_order_pdf":
			logger.warning(
				"Rejecting unsupported SQS message action",
				component="lambda-handler",
				operation="handle_sqs_event",
				message_id=message_id,
				action=body.get("action"),
			)
			if message_id:
				failures.append({"itemIdentifier": message_id})
			continue
		try:
			order_pdf_service.process_order_pdf_download_message(body)
		except Exception as exc:  # noqa: BLE001 - ask SQS to retry real processing failures.
			logger.warning(
				"Legal order PDF SQS message failed",
				component="lambda-handler",
				operation="handle_sqs_event",
				message_id=message_id,
				error=str(exc),
			)
			if message_id:
				failures.append({"itemIdentifier": message_id})
	return {"batchItemFailures": failures}


def _bounded_int(value, *, default: int, minimum: int, maximum: int) -> int:
	try:
		parsed = int(value)
	except (TypeError, ValueError):
		parsed = default
	return min(max(parsed, minimum), maximum)


def _hash_id(value) -> str:
	import hashlib
	return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:12]
