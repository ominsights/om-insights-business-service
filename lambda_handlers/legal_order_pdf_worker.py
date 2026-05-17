"""SQS Lambda entrypoint for Legal order PDF downloads.

This worker handles only SQS records for legal order PDF downloads. It returns
partial batch failures so AWS retries only the messages that failed validation
or processing, while successful records are acknowledged.
"""

import json


def handler(event, context):
    """Process legal order PDF download messages and report per-record failures."""
    from shared_layer.logging import StructuredLogger

    from exceptions import register_business_exceptions

    register_business_exceptions()
    logger = StructuredLogger.get_logger("business-service")
    failures = []
    order_pdf_service = None
    records = event.get("Records") or []

    for record in records:
        message_id = record.get("messageId") or record.get("messageID")
        try:
            body = json.loads(record.get("body") or "{}")
        except json.JSONDecodeError as exc:
            logger.warning(
                "Rejecting malformed SQS message",
                component="legal-order-pdf-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                error_type=exc.__class__.__name__,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        if not isinstance(body, dict):
            logger.warning(
                "Rejecting non-object SQS message",
                component="legal-order-pdf-worker",
                operation="handle_sqs_event",
                message_id=message_id,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        if body.get("action") != "download_legal_order_pdf":
            logger.warning(
                "Rejecting unsupported SQS message action",
                component="legal-order-pdf-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                action=body.get("action"),
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        try:
            if order_pdf_service is None:
                from services.verticals.legal.container import get_legal_container

                order_pdf_service = get_legal_container().order_pdf_service
            order_pdf_service.process_order_pdf_download_message(body)
            logger.info(
                "Legal order PDF SQS message processed",
                component="legal-order-pdf-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                **_message_context(body),
            )
        except Exception as exc:  # noqa: BLE001 - ask SQS to retry real processing failures.
            logger.warning(
                "Legal order PDF SQS message failed",
                component="legal-order-pdf-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                error_type=exc.__class__.__name__,
                **_message_context(body),
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
    logger.info(
        "Legal order PDF SQS batch completed",
        component="legal-order-pdf-worker",
        operation="handle_sqs_event",
        record_count=len(records),
        failure_count=len(failures),
    )
    return {"batchItemFailures": failures}


def _message_context(body):
    if not isinstance(body, dict):
        return {}
    return {
        "business_id": body.get("business_id"),
        "matter_id": body.get("matter_id"),
        "project_id": body.get("project_id"),
        "order_id": body.get("order_id"),
        "action": body.get("action"),
    }
