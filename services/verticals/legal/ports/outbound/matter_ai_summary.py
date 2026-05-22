"""Legal matter AI summary worker transport contracts."""

from __future__ import annotations

from typing import Any, Protocol


class LegalMatterAISummaryTransportPort(Protocol):
    """Queue transport for asynchronous Legal matter summary generation."""

    def send_summary_message(
        self,
        *,
        queue_url: str,
        message: dict[str, Any],
        message_group_id: str,
        deduplication_id: str,
    ) -> None:
        """Send one production worker message to the matter AI summary queue."""
