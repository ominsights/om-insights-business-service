"""Document and project repositories.

Documents and projects are the generic workspace storage layer used by core
Business Service and verticals. File parsing/chunking belongs to File
Processing; this package stores metadata, ownership, and cleanup query shapes.
"""

from repositories.documents.document_repository import DocumentRepository
from repositories.documents.project_repository import ProjectRepository

__all__ = ["DocumentRepository", "ProjectRepository"]
