"""Legal obligation review worker transport contracts."""

from __future__ import annotations

from typing import Any, Protocol


class LegalObligationReviewTransportPort(Protocol):
    """Queue transport for asynchronous Legal obligation review."""

    def send_obligation_review_message(
        self,
        *,
        queue_url: str,
        message: dict[str, Any],
        message_group_id: str,
        deduplication_id: str,
    ) -> None:
        """Send one production worker message to the obligation review queue."""

