"""Route-facing Legal order PDF download service facade.

Dispatch, download, queue, dedupe, and filename behavior live in focused
internal modules under `services.verticals.legal.order_pdfs`.
"""

from __future__ import annotations

from adapters.verticals.legal.order_pdf_adapter import LegalOrderPdfTransportAdapter
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.ports.outbound.documents import (
    DocumentLibraryPort,
    DocumentProcessingPort,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.order_pdfs.dedupe import LegalOrderPdfDedupeMixin
from services.verticals.legal.order_pdfs.dispatch import LegalOrderPdfDispatchMixin
from services.verticals.legal.order_pdfs.download import LegalOrderPdfDownloadMixin
from services.verticals.legal.order_pdfs.filenames import LegalOrderPdfFilenamesMixin
from services.verticals.legal.order_pdfs.queue import LegalOrderPdfQueueMixin


class LegalOrderPdfDownloadService(
    LegalOrderPdfDispatchMixin,
    LegalOrderPdfDownloadMixin,
    LegalOrderPdfQueueMixin,
    LegalOrderPdfDedupeMixin,
    LegalOrderPdfFilenamesMixin,
):
    """Downloads provider order PDFs into the matter-owned project."""

    def __init__(
        self,
        *,
        settings: LegalVerticalSettings,
        document_service: DocumentLibraryPort,
        processing_trigger_service: DocumentProcessingPort,
        matter_repository: LegalMatterRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        transport_adapter: LegalOrderPdfTransportAdapter | None = None,
    ) -> None:
        self.settings = settings
        self.document_service = document_service
        self.processing_trigger_service = processing_trigger_service
        self.matter_repository = matter_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.transport_adapter = transport_adapter or LegalOrderPdfTransportAdapter(settings)
