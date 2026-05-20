"""Document wiring owned by the document bounded area.

Documents own project metadata, upload metadata, storage handoff, and File
Processing triggers. Future extraction keeps this file as the service-local
composition root while the root container becomes only an app composer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.documents import DocumentRepository, ProjectRepository
    from services.documents.document_service import DocumentService
    from services.documents.processing_trigger import DocumentProcessingTriggerService
    from services.documents.project_service import ProjectService
    from services.documents.scope_validation_service import DocumentScopeValidationService


class DocumentsContainer:
    """Lazy document/project dependencies behind one owner-local boundary."""

    def __init__(self, root: "Container"):
        self._root = root
        self._document_repo = None
        self._project_repo = None
        self._document_service = None
        self._processing_trigger_service = None
        self._project_service = None
        self._scope_validation_service = None

    @property
    def document_repo(self) -> "DocumentRepository":
        if self._document_repo is None:
            from repositories.documents import DocumentRepository

            self._document_repo = DocumentRepository(self._root.mongodb)
        return self._document_repo

    @property
    def project_repo(self) -> "ProjectRepository":
        if self._project_repo is None:
            from repositories.documents import ProjectRepository

            self._project_repo = ProjectRepository(self._root.mongodb)
        return self._project_repo

    @property
    def document_service(self) -> "DocumentService":
        if self._document_service is None:
            from services.documents.document_service import DocumentService

            self._document_service = DocumentService(
                document_repo=self.document_repo,
                settings=self._root.settings,
                storage_adapter=self._root.document_storage_adapter,
                context_engine_adapter=self._root.context_engine_adapter,
                resource_counter_service=self._root.billing_entitlements.resource_counter_service,
            )
        return self._document_service

    @property
    def document_processing_trigger_service(
        self,
    ) -> "DocumentProcessingTriggerService":
        if self._processing_trigger_service is None:
            from services.documents.processing_trigger import DocumentProcessingTriggerService

            self._processing_trigger_service = DocumentProcessingTriggerService(
                self._root.file_processing_adapter,
                default_bucket=self._root.settings.s3_bucket_name,
            )
        return self._processing_trigger_service

    @property
    def project_service(self) -> "ProjectService":
        if self._project_service is None:
            from services.documents.project_service import ProjectService

            self._project_service = ProjectService(
                project_repo=self.project_repo,
                document_repo=self.document_repo,
                document_service=self.document_service,
            )
        return self._project_service

    @property
    def scope_validation_service(self) -> "DocumentScopeValidationService":
        if self._scope_validation_service is None:
            from services.documents.scope_validation_service import DocumentScopeValidationService

            self._scope_validation_service = DocumentScopeValidationService(
                document_repo=self.document_repo,
                project_repo=self.project_repo,
            )
        return self._scope_validation_service
