"""
Project Service
================

Service for project/workspace management.
Groups documents securely under a business ID.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from shared_layer.logging import StructuredLogger

from services.documents.ports import DocumentCleanupPort
from services.documents.ports import ProjectWorkspacePort

logger = StructuredLogger.get_logger("business-service")


class ProjectService(ProjectWorkspacePort):
    """
    Service for project management.
    """

    def __init__(
        self,
        project_repo,
        document_repo=None,
        document_service: DocumentCleanupPort | None = None,
    ):
        """
        Initialize project service.

        Args:
                project_repo: ProjectRepository instance
                document_repo: DocumentRepository instance (for cascade deletes)
                document_service: Canonical document cleanup service when available
        """
        self._repo = project_repo
        self._document_repo = document_repo
        self._document_service = document_service

    def create_project(
        self,
        business_id: str,
        name: str,
        description: str = "",
        tags: Optional[List[str]] = None,
        is_default: bool = False,
    ) -> Dict[str, Any]:
        """Create a new project."""
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)

        project = {
            "_id": project_id,
            "project_id": project_id,
            "business_id": business_id,
            "name": name,
            "description": description,
            "tags": tags or [],
            "is_default": is_default,
            "created_at": now,
            "updated_at": now,
        }

        self._repo.insert(project)
        logger.info(
            "Project created",
            component="ProjectService",
            operation="create_project",
            business_id=business_id,
            project_id=project_id,
            is_default=is_default,
        )

        return project

    def create_default_project(self, business_id: str) -> Dict[str, Any]:
        """
        Create the default "General" project for a newly registered business.
        Idempotent — skips if one already exists.
        """
        existing = self._repo.find_default(business_id)
        if existing:
            return existing

        return self.create_project(
            business_id=business_id,
            name="General",
            description="Default project for all uploads. Documents uploaded without a specific project land here.",
            tags=["default"],
            is_default=True,
        )

    def get_default_project_id(self, business_id: str) -> Optional[str]:
        """Get the default project ID for a business."""
        project = self._repo.find_default(business_id)
        return project.get("project_id") if project else None

    def list_projects_with_documents(
        self, business_id: str, documents_limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get all projects with nested documents.
        Uses $lookup aggregation — single server-side join.
        """
        return self._repo.find_by_business_with_documents(business_id, documents_limit=documents_limit)

    def delete_project(self, project_id: str, business_id: str) -> bool:
        """
        Delete a project and cascade-delete its associated documents.
        Default projects cannot be deleted.
        """
        project = self._repo.find_by_id(project_id, business_id)

        if not project:
            return False

        if project.get("is_default"):
            raise ValueError("The default General project cannot be deleted.")

        # Cascade through DocumentService when available so project deletes
        # remove raw files, processed artifacts, and retrievable chunks too.
        if self._document_service and self._document_repo:
            for document in self._document_repo.find_by_project(project_id, business_id):
                document_id = document.get("document_id") or document.get("_id")
                if not document_id:
                    continue
                try:
                    self._document_service.delete_document(str(document_id), business_id)
                except Exception as e:
                    logger.error(
                        "Project document cleanup failed",
                        component="ProjectService",
                        operation="delete_project",
                        business_id=business_id,
                        project_id=project_id,
                        document_id=str(document_id),
                        error=str(e),
                    )
        elif self._document_repo:
            self._document_repo.delete_by_project(project_id, business_id)

        self._repo.delete(project_id, business_id)

        logger.info(
            "Project deleted",
            component="ProjectService",
            operation="delete_project",
            business_id=business_id,
            project_id=project_id,
        )
        return True
