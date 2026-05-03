"""Business logic for legal matters."""

from __future__ import annotations

from typing import Any

from repositories.document_repository import DocumentRepository
from repositories.project_repository import ProjectRepository

from .models import CreateLegalMatterRequest, UpdateLegalMatterRequest
from .repository import LegalMatterRepository


class LegalMatterService:
    """Service layer for matter lifecycle operations."""

    def __init__(
        self,
        repository: LegalMatterRepository,
        document_repository: DocumentRepository,
        project_repository: ProjectRepository,
    ):
        self.repository = repository
        self.document_repository = document_repository
        self.project_repository = project_repository

    def list_matters(
        self,
        business_id: str,
        *,
        status: str | None,
        query_text: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[dict[str, Any]], int]:
        return self.repository.list(
            business_id,
            status=status,
            query_text=query_text,
            page=page,
            page_size=page_size,
        )

    def create_matter(self, business_id: str, payload: CreateLegalMatterRequest) -> dict[str, Any]:
        self._validate_links(
            business_id,
            linked_project_id=payload.linked_project_id,
            linked_document_ids=payload.linked_document_ids,
        )
        return self.repository.create(business_id, payload)

    def get_matter(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        return self.repository.find_by_id(business_id, matter_id)

    def update_matter(
        self,
        business_id: str,
        matter_id: str,
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        values = payload.model_dump(exclude_unset=True)
        self._validate_links(
            business_id,
            linked_project_id=values.get("linked_project_id"),
            linked_document_ids=values.get("linked_document_ids"),
        )
        return self.repository.update(business_id, matter_id, payload)

    def archive_matter(self, business_id: str, matter_id: str) -> bool:
        return self.repository.soft_delete(business_id, matter_id)

    def _validate_links(
        self,
        business_id: str,
        *,
        linked_project_id: str | None,
        linked_document_ids: list[str] | None,
    ) -> None:
        if linked_project_id:
            project = self.project_repository.find_by_id(linked_project_id, business_id)
            if not project:
                raise ValueError("Linked project was not found for this business")

        for document_id in linked_document_ids or []:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                raise ValueError(f"Linked document was not found: {document_id}")
