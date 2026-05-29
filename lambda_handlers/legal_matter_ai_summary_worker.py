"""SQS Lambda entrypoint for Legal matter AI summary and observe-only QA jobs.

Generation messages may complete or fail summary rows. Judge messages must only
update judge job/observation state; they must never fail a completed summary.
"""

from __future__ import annotations

import json
from typing import Any


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:  # noqa: ARG001 - Lambda signature.
    """Process SQS matter-summary jobs with partial-batch failure reporting."""

    from shared_layer.logging import StructuredLogger

    from exceptions import register_business_exceptions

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
                "Rejecting malformed Legal matter AI summary SQS message",
                component="legal-matter-ai-summary-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                error_type=exc.__class__.__name__,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        if not isinstance(payload, dict):
            logger.warning(
                "Rejecting non-object Legal matter AI summary SQS message",
                component="legal-matter-ai-summary-worker",
                operation="handle_sqs_event",
                message_id=message_id,
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        action = payload.get("action")
        if action not in {"generate_legal_matter_ai_summary", "observe_legal_matter_ai_summary"}:
            logger.warning(
                "Rejecting unsupported Legal matter AI summary SQS action",
                component="legal-matter-ai-summary-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                action=payload.get("action"),
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
            continue
        try:
            if matter_service is None:
                from services.verticals.legal.container import get_legal_container

                matter_service = get_legal_container().service
            if action == "observe_legal_matter_ai_summary":
                matter_service.process_legal_intelligence_judge_message(payload)
            else:
                matter_service.process_matter_ai_summary_message(payload)
            logger.info(
                "Legal matter AI summary SQS message processed",
                component="legal-matter-ai-summary-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                **_message_context(payload),
            )
        except Exception as exc:  # noqa: BLE001 - SQS partial failure contract.
            logger.warning(
                "Legal matter AI summary worker record failed",
                component="legal-matter-ai-summary-worker",
                operation="handle_sqs_event",
                message_id=message_id,
                error_type=exc.__class__.__name__,
                **_message_context(payload),
            )
            if message_id:
                failures.append({"itemIdentifier": message_id})
    logger.info(
        "Legal matter AI summary SQS batch completed",
        component="legal-matter-ai-summary-worker",
        operation="handle_sqs_event",
        record_count=len(records),
        failure_count=len(failures),
    )
    return {"batchItemFailures": failures}


def _message_context(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "business_id": body.get("business_id"),
        "matter_id": body.get("matter_id"),
        "summary_id": body.get("summary_id"),
        "action": body.get("action"),
    }
