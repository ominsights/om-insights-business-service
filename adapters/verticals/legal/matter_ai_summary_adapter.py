"""Outbound queue adapter for Legal matter AI summary jobs."""

from __future__ import annotations

import json
from time import perf_counter
from typing import Any

from shared_layer.logging import StructuredLogger

from services.common.observability import duration_ms, log_fingerprint
from services.verticals.legal.config import LegalVerticalSettings

logger = StructuredLogger.get_logger("business-service.legal-matter-ai-summary-transport")


class LegalMatterAISummaryTransportAdapter:
    """Transport boundary for matter summary SQS messages."""

    def __init__(self, settings: LegalVerticalSettings):
        self._settings = settings
        self._sqs_client: Any | None = None

    def send_summary_message(
        self,
        *,
        queue_url: str,
        message: dict[str, Any],
        message_group_id: str,
        deduplication_id: str,
    ) -> None:
        """Send one production worker message to the Legal matter-summary FIFO queue."""

        body = json.dumps(message, sort_keys=True, separators=(",", ":"))
        started_at = perf_counter()
        try:
            self._get_sqs_client().send_message(
                QueueUrl=queue_url,
                MessageBody=body,
                MessageGroupId=message_group_id,
                MessageDeduplicationId=deduplication_id,
            )
        except Exception as exc:  # noqa: BLE001 - adapter boundary records transport context.
            logger.warning(
                "Legal matter AI summary queue send failed",
                component="LegalMatterAISummaryTransportAdapter",
                operation="send_summary_message",
                queue_name=self._queue_name(queue_url),
                business_id=message.get("business_id"),
                matter_id=message.get("matter_id"),
                summary_id=message.get("summary_id"),
                body_bytes=len(body.encode("utf-8")),
                duration_ms=duration_ms(started_at),
                deduplication_id_hash=log_fingerprint(deduplication_id),
                error_type=exc.__class__.__name__,
            )
            raise

    @staticmethod
    def _queue_name(queue_url: str) -> str:
        return str(queue_url).rstrip("/").rsplit("/", 1)[-1]

    def _get_sqs_client(self):
        if self._sqs_client is None:
            import boto3

            self._sqs_client = boto3.client("sqs", region_name=self._settings.aws_region)
        return self._sqs_client
