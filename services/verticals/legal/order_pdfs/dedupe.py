"""Legal order PDF dedupe methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.order_pdfs.dependencies import *


class LegalOrderPdfDedupeMixin:
    """Internal workflow slice mixed into LegalOrderPdfDownloadService."""

    def _dedupe_orders(self, orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep one provider order per stable identity before queueing downloads."""
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for order in orders:
            order_id = self._order_identity(order)
            provider_filename = self._provider_order_filename(order)
            keys: set[str] = set()
            if order_id:
                keys.add(f"source_order_id:{order_id.strip().lower()}")
            if provider_filename:
                keys.add(f"source_order_filename:{provider_filename.strip().lower()}")
                keys.update(self._filename_dedup_keys(provider_filename))
            if keys and keys & seen:
                continue
            seen.update(keys)
            deduped.append(order)
        return deduped

    def _existing_order_actions_by_id(
        self,
        *,
        business_id: str,
        matter_id: str,
    ) -> dict[str, dict[str, Any]]:
        if hasattr(self.action_repository, "list_order_actions_by_matter"):
            actions = self.action_repository.list_order_actions_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        else:
            actions = self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        return {str(action.get("source_order_id")): action for action in actions if action.get("source_order_id")}

    def _existing_project_order_docs(
        self,
        *,
        business_id: str,
        project_id: str,
    ) -> dict[str, str]:
        """Check if the project already has order documents.

        Returns a dict of stable order-document dedup keys -> document_id.
        Metadata keys are preferred for new documents; filename keys preserve
        compatibility with older provider order PDFs already in the project.
        """
        try:
            if hasattr(self.document_service, "list_project_documents"):
                docs = self.document_service.list_project_documents(business_id=business_id, project_id=project_id)
            else:
                return {}
            result: dict[str, str] = {}
            for doc in docs:
                doc_id = doc.get("document_id") or doc.get("_id")
                if not doc_id:
                    continue
                for key in self._document_dedup_keys(doc):
                    result[key] = str(doc_id)
            return result
        except Exception as exc:  # noqa: BLE001 - dedup is best-effort; download path still validates.
            logger.warning(
                "Could not inspect existing project order documents for dedup",
                component="LegalOrderPdfDownloadService",
                operation="existing_project_order_docs",
                business_id=business_id,
                project_id=project_id,
                error=str(exc),
            )
            return {}

    def _find_existing_order_document_id(
        self,
        existing_docs: dict[str, str],
        *,
        order: dict[str, Any],
        order_id: str,
        matter: dict[str, Any],
    ) -> str | None:
        for key in self._order_dedup_keys(order=order, order_id=order_id, matter=matter):
            document_id = existing_docs.get(key)
            if document_id:
                return document_id
        return None

    def _order_document_metadata(
        self,
        *,
        matter: dict[str, Any],
        matter_id: str,
        project_id: str,
        order: dict[str, Any],
        order_id: str,
    ) -> dict[str, Any]:
        provider_filename = self._provider_order_filename(order)
        return {
            "document_type": "court_order",
            "matter_id": matter_id,
            "matter_title": matter.get("title"),
            "matter_cnr_number": matter.get("cnr_number"),
            "matter_case_number": matter.get("case_number"),
            "matter_court_name": matter.get("court_name"),
            "project_id": project_id,
            "source": "provider_auto_download",
            "source_origin": "provider_import",
            "legal_source_origin": "provider_import",
            "source_provider": "ecourts_india",
            "source_cnr_number": matter.get("cnr_number"),
            "source_snapshot_id": matter.get("import_snapshot_id"),
            "import_snapshot_id": matter.get("import_snapshot_id"),
            "source_material_phase": "initial_import" if matter.get("import_snapshot_id") else "provider_refresh",
            "source_order_id": order_id,
            "source_order_filename": provider_filename,
            "source_order_key": self._source_order_key(matter=matter, provider_filename=provider_filename),
            "order_date": order.get("order_date"),
            "order_number": order.get("order_number"),
            "source_ref": order.get("source_ref"),
        }

    def _order_dedup_keys(
        self,
        *,
        order: dict[str, Any],
        order_id: str,
        matter: dict[str, Any],
    ) -> set[str]:
        keys: set[str] = set()
        provider_filename = self._provider_order_filename(order)
        source_key = self._source_order_key(matter=matter, provider_filename=provider_filename)
        if source_key:
            keys.add(f"source_order_key:{source_key}")
        if order_id:
            keys.add(f"source_order_id:{order_id.strip().lower()}")
        if provider_filename:
            keys.add(f"source_order_filename:{provider_filename.lower()}")
            keys.add(f"filename:{provider_filename.lower()}")
        keys.update(self._filename_dedup_keys(self._order_filename(order, order_id)))
        return keys

    def _document_dedup_keys(self, doc: dict[str, Any]) -> set[str]:
        keys: set[str] = set()
        metadata = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
        for metadata_key, prefix in [
            ("source_order_key", "source_order_key"),
            ("source_order_id", "source_order_id"),
            ("source_order_filename", "source_order_filename"),
        ]:
            value = str(metadata.get(metadata_key) or "").strip().lower()
            if value:
                keys.add(f"{prefix}:{value}")
        keys.update(self._filename_dedup_keys(str(doc.get("filename") or "")))
        return keys

    def _filename_dedup_keys(self, filename: str) -> set[str]:
        normalized = str(filename or "").strip().lower()
        if not normalized or not normalized.endswith(".pdf"):
            return set()
        keys = {f"filename:{normalized}"}
        cnr_stripped = provider_filename_key(normalized)
        if cnr_stripped != normalized and cnr_stripped.endswith(".pdf"):
            keys.add(f"filename:{cnr_stripped}")
            keys.add(f"source_order_filename:{cnr_stripped}")
        if "_" in normalized:
            suffix = normalized.rsplit("_", 1)[-1]
            if suffix.endswith(".pdf"):
                keys.add(f"filename:{suffix}")
                keys.add(f"source_order_filename:{suffix}")
        return keys

    def _source_order_key(self, *, matter: dict[str, Any], provider_filename: str | None) -> str | None:
        cnr_number = str(matter.get("cnr_number") or "").strip().upper()
        filename = str(provider_filename or "").strip().lower()
        if not cnr_number or not filename:
            return None
        return f"ecourts_india:{cnr_number}:{filename}"

    def _link_existing_order_document(
        self,
        *,
        business_id: str,
        matter_id: str,
        order_id: str,
        order: dict[str, Any],
        document_id: str,
    ) -> None:
        """Link an already-existing project document to the new matter without re-downloading."""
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
        )
        logger.info(
            "Linked existing project document to re-imported matter",
            component="LegalOrderPdfDownloadService",
            operation="link_existing_order_document",
            business_id=business_id,
            matter_id=matter_id,
            order_id=order_id,
            document_id=document_id,
        )

    def _order_identity(self, order: dict[str, Any]) -> str | None:
        return str(order.get("order_id") or order.get("source_ref") or "").strip() or None

    def _has_download_source(self, order: dict[str, Any], *, matter: dict[str, Any]) -> bool:
        """Check if we have a viable path to download this order's PDF.

        Primary: CNR + filename → order-md endpoint (documented, ₹1.25/call).
        Fallback: direct order_url (unconfirmed reliability from eCourtsIndia).
        """
        cnr_number = str(matter.get("cnr_number") or "").strip()
        if cnr_number and self._provider_order_filename(order):
            return True
        return bool(str(order.get("order_url") or "").strip())
