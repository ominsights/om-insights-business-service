"""Legal order-PDF transport contracts."""

from __future__ import annotations

from typing import Any, Protocol


class LegalOrderPdfTransportPort(Protocol):
    """Raw transport capability for Legal court-order PDF workflows."""

    def download_direct_pdf(self, order_url: str) -> bytes:
        """Download and validate a provider direct/presigned PDF URL."""

    def download_order_markdown_pdf(self, *, cnr_number: str, filename: str) -> bytes:
        """Download the provider order-md PDF generated for a CNR/order file."""

    def send_download_message(
        self,
        *,
        queue_url: str,
        message: dict[str, Any],
        message_group_id: str,
        deduplication_id: str,
    ) -> None:
        """Send one production worker message to the Legal order-PDF queue."""
