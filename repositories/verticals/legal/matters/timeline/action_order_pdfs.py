"""Order-PDF persistence primitives for legal action ledger rows."""

from __future__ import annotations

from datetime import datetime, timezone

from pymongo import ReturnDocument


class LegalActionLedgerOrderPdfMixin:
    """Store download claim/status fields for source-order obligations."""

    def set_order_pdf_status(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        pdf_status: str,
        document_id: str | None = None,
        download_error: str | None = None,
        attempted_at: datetime | None = None,
        set_attempted: bool = True,
    ) -> int:
        self._ensure_indexes()

        updates: dict[str, object] = {
            "source_order_pdf_status": pdf_status,
            "source_order_download_error": download_error,
            "updated_at": datetime.now(timezone.utc),
        }
        if set_attempted:
            updates["source_order_download_attempted_at"] = attempted_at or datetime.now(timezone.utc)
        if document_id:
            updates["source_order_document_id"] = document_id
            updates["source_document_id"] = document_id
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_order_id": source_order_id,
                "is_active": True,
            },
            {"$set": updates},
        )
        return result.modified_count

    def claim_order_pdf_download(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        attempted_at: datetime,
    ) -> bool:
        self._ensure_indexes()

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_order_id": source_order_id,
                "is_active": True,
                "$or": [
                    {"source_order_document_id": {"$exists": False}},
                    {"source_order_document_id": None},
                    {"source_order_document_id": ""},
                ],
                "source_order_pdf_status": {
                    "$nin": ["downloading", "downloaded"],
                },
            },
            {
                "$set": {
                    "source_order_pdf_status": "downloading",
                    "source_order_download_attempted_at": attempted_at,
                    "source_order_download_error": None,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return result is not None
