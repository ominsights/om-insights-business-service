"""Business-owned validation for CE/MCP document retrieval scope."""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class DocumentScopeValidationService:
    """Validate requested document/project scope without exposing other tenants."""

    def __init__(self, *, document_repo, project_repo) -> None:
        self._document_repo = document_repo
        self._project_repo = project_repo

    def validate_scope(
        self,
        *,
        business_id: str,
        document_ids: list[str] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Return the owned subset for a CE evidence scope request."""
        requested_document_ids = self._normalize_ids(document_ids or [])
        owned_documents = self._document_repo.find_by_ids(business_id, requested_document_ids)
        owned_by_id = {
            str(document.get("document_id") or document.get("_id") or "").strip(): document
            for document in owned_documents or []
            if str(document.get("document_id") or document.get("_id") or "").strip()
        }
        owned_document_ids = [document_id for document_id in requested_document_ids if document_id in owned_by_id]
        rejected_document_ids = [
            {"document_id": document_id, "reason": "not_owned_or_missing"}
            for document_id in requested_document_ids
            if document_id not in owned_by_id
        ]

        normalized_project_id = str(project_id or "").strip() or None
        project_owned: bool | None = None
        project_document_ids: list[str] = []
        if normalized_project_id:
            project_owned = self._project_repo.find_by_id(normalized_project_id, business_id) is not None
            if project_owned:
                project_document_ids = self._normalize_ids(
                    document.get("document_id") or document.get("_id")
                    for document in self._document_repo.find_by_project(normalized_project_id, business_id)
                )

        status = self._status(
            requested_document_ids=requested_document_ids,
            rejected_document_ids=rejected_document_ids,
            project_id=normalized_project_id,
            project_owned=project_owned,
        )
        if rejected_document_ids or project_owned is False:
            logger.warning(
                "Document scope validation rejected out-of-scope identifiers",
                component="DocumentScopeValidationService",
                operation="validate_scope",
                business_id=business_id,
                requested_document_count=len(requested_document_ids),
                rejected_document_count=len(rejected_document_ids),
                project_requested=bool(normalized_project_id),
                project_owned=project_owned,
            )

        return {
            "status": status,
            "document_ids": {
                "requested": requested_document_ids,
                "owned": owned_document_ids,
                "rejected": rejected_document_ids,
            },
            "project": {
                "requested": normalized_project_id,
                "owned": project_owned,
                "document_ids": project_document_ids,
            },
        }

    @staticmethod
    def _normalize_ids(values) -> list[str]:
        seen: set[str] = set()
        normalized: list[str] = []
        for value in values or []:
            text = str(value or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            normalized.append(text)
        return normalized

    @staticmethod
    def _status(
        *,
        requested_document_ids: list[str],
        rejected_document_ids: list[dict[str, str]],
        project_id: str | None,
        project_owned: bool | None,
    ) -> str:
        if not requested_document_ids and not project_id:
            return "no_scope"
        if rejected_document_ids or project_owned is False:
            owned_count = len(requested_document_ids) - len(rejected_document_ids)
            if owned_count > 0 or project_owned is True:
                return "partially_valid"
            return "invalid"
        return "valid"
