"""Legal order PDF download methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.order_pdfs.dependencies import *
from services.verticals.legal.order_pdfs.local_guard import (
    local_order_pdf_upload_lock,
)


class LegalOrderPdfDownloadMixin:
    """Internal workflow slice mixed into LegalOrderPdfDownloadService."""

    def _download_and_store_order_pdf(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order: dict[str, Any],
        order_id: str,
        user_id: str | None,
        attempted_at: datetime,
    ) -> None:
        try:
            with local_order_pdf_upload_lock:
                matter = self.matter_repository.find_by_id(business_id, matter_id) or {}
                existing_doc_id = self._find_existing_order_document_id(
                    self._existing_project_order_docs(
                        business_id=business_id, project_id=project_id
                    ),
                    order=order,
                    order_id=order_id,
                    matter=matter,
                )
                if existing_doc_id:
                    self._link_existing_order_document(
                        business_id=business_id,
                        matter_id=matter_id,
                        order_id=order_id,
                        order=order,
                        document_id=existing_doc_id,
                    )
                    return
                content = self._download_order_pdf(order, matter=matter)
                filename = self._order_filename(order, order_id)
                result = self.document_service.upload_document(
                    business_id=business_id,
                    filename=filename,
                    content=content,
                    mime_type="application/pdf",
                    project_id=project_id,
                    metadata=self._order_document_metadata(
                        matter=matter,
                        matter_id=matter_id,
                        project_id=project_id,
                        order=order,
                        order_id=order_id,
                    ),
                )
            document_id = result["document_id"]
            self.matter_repository.append_document_link(
                business_id,
                matter_id,
                LegalMatterDocumentLink(
                    document_id=document_id,
                    role=LegalMatterDocumentRole.order,
                ),
            )
            self.timeline_repository.link_document_to_order(
                business_id=business_id,
                matter_id=matter_id,
                document_id=document_id,
                order_id=order_id,
                order_date=order.get("order_date"),
            )
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=LegalOrderPdfStatus.downloaded.value,
                document_id=document_id,
                attempted_at=attempted_at,
            )
            self._trigger_processing(
                business_id=business_id,
                matter_id=matter_id,
                matter=matter,
                project_id=project_id,
                document_id=document_id,
                filename=filename,
                file_size=len(content),
                user_id=user_id,
                order=order,
                order_id=order_id,
            )
            logger.info(
                "Downloaded legal order PDF into matter project",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order_id=order_id,
                document_id=document_id,
            )
        except (
            Exception
        ) as exc:  # noqa: BLE001 - boundary logs and records provider/runtime failure.
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=self._failure_status(exc).value,
                download_error=self._error_message(exc),
                attempted_at=attempted_at,
            )
            logger.warning(
                "Legal order PDF download failed",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                error=str(exc),
            )

    def _download_order_pdf(
        self, order: dict[str, Any], *, matter: dict[str, Any]
    ) -> bytes:
        """Download order PDF using the provider's documented order-md endpoint.

        Primary path: order-md endpoint (₹1.25/call, reliable, returns pdfBase64).
        Fallback: direct order_url download (only if order-md is unavailable).

        The order_url field from case detail responses is NOT confirmed to be a
        free downloadable link from eCourtsIndia. The documented and predictable
        way to get order PDFs is through the order-md endpoint.
        """
        cnr_number = str(matter.get("cnr_number") or "").strip()
        filename = self._provider_order_filename(order)

        # Primary: use the documented order-md endpoint (predictable, paid)
        if cnr_number and filename:
            return self._download_order_markdown_pdf(
                cnr_number=cnr_number, filename=filename
            )

        # Fallback: attempt direct URL only if order-md is not possible
        order_url = str(order.get("order_url") or "").strip()
        if order_url:
            return self._download_pdf(order_url)

        raise ValueError(
            "Provider did not return a downloadable PDF source (no filename for order-md and no order_url)"
        )

    def _download_pdf(self, order_url: str) -> bytes:
        """Delegate direct provider/presigned PDF transport to the adapter."""
        return self.transport_adapter.download_direct_pdf(order_url)

    def _download_order_markdown_pdf(self, *, cnr_number: str, filename: str) -> bytes:
        """Delegate order-md provider transport to the adapter."""
        return self.transport_adapter.download_order_markdown_pdf(
            cnr_number=cnr_number,
            filename=filename,
        )
