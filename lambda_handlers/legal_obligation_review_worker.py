"""SQS Lambda entrypoint for Legal matter obligation review jobs."""

from __future__ import annotations

import json
from typing import Any


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:  # noqa: ARG001 - Lambda signature.
    """Process SQS obligation-review jobs with partial-batch failure reporting."""

    from shared_layer.logging import StructuredLogger

    from exceptions import register_business_exceptions
    from services.verticals.legal.matters.obligation_review.constants import OBLIGATION_REVIEW_ACTION

    register_business_exceptions()
    logger = StructuredLogger.get_logger("business-service")
    failures: list[dict[str, str]] = []
    matter_service = None
    records = event.get("Records") or []
    for record in records:
        message_id = record.get("messageId") or record.get("messageID")
        try:
            payload = json.loads(record.get("body") or "{}")
        except json.JSONDecodeError as exc:
            logger.warning(
                "Rejecting malformed Legal obligation review SQS message",
                component="legal-obligation-review-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                error_type=exc.__class__.__name__,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        if not isinstance(payload, dict) or payload.get("action") != OBLIGATION_REVIEW_ACTION:
            logger.warning(
                "Rejecting unsupported Legal obligation review SQS message",
                component="legal-obligation-review-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                action=(payload or {}).get("action") if isinstance(payload, dict) else None,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        try:
            if matter_service is None:
                from services.verticals.legal.container import get_legal_container

                matter_service = get_legal_container().service
            matter_service.process_legal_obligation_review_message(payload)
            logger.info(
                "Legal obligation review SQS message processed",
                component="legal-obligation-review-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                business_id=payload.get("business_id"),
                matter_id=payload.get("matter_id"),
                run_id=payload.get("run_id"),
            )
        except Exception as exc:  # noqa: BLE001 - SQS partial failure contract.
            logger.warning(
                "Legal obligation review worker record failed",
                component="legal-obligation-review-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                business_id=payload.get("business_id"),
                matter_id=payload.get("matter_id"),
                run_id=payload.get("run_id"),
                error_type=exc.__class__.__name__,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}

