"""
Project Service
================

Service for project/workspace management.
Groups documents securely under a business ID.
"""

import sys

sys.path.insert(0, '..')

import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, List, Any

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class ProjectService:
    """
    Service for project management.
    """
    
    def __init__(self, mongodb_client):
        """
        Initialize project service.
        """
        self._db = mongodb_client
    
    def create_project(self, business_id: str, name: str, description: str = "", tags: List[str] = None, is_default: bool = False) -> Dict[str, Any]:
        """
        Create a new project.
        """
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        
        project = {
            "_id": project_id,
            "project_id": project_id,
            "business_id": business_id,
            "name": name,
            "description": description,
            "tags": tags or [],
            "is_default": is_default,
            "created_at": now,
            "updated_at": now
        }
        
        self._db.insert_one("projects", project)
        logger.info("Project created", component="ProjectService", operation="create_project", business_id=business_id, project_id=project_id, is_default=is_default)
        
        return project

    def create_default_project(self, business_id: str) -> Dict[str, Any]:
        """
        Create the default "General" project for a newly registered business.
        Idempotent — skips if one already exists.
        """
        existing = self._db.find_one("projects", {"business_id": business_id, "is_default": True})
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
        """
        Get the default project ID for a business.
        Returns None if no default project exists (shouldn't happen for new businesses).
        """
        project = self._db.find_one("projects", {"business_id": business_id, "is_default": True})
        return project.get("project_id") if project else None
        
    def list_projects_with_documents(self, business_id: str) -> List[Dict[str, Any]]:
        """
        Get all projects for a business with their nested documents.
        Uses a single MongoDB $lookup aggregation for O(1) server-side join.
        """
        pipeline = [
            {"$match": {"business_id": business_id}},
            {"$sort": {"is_default": -1, "updated_at": -1}},
            {"$lookup": {
                "from": "documents",
                "localField": "project_id",
                "foreignField": "project_id",
                "as": "documents"
            }},
            {"$project": {
                "_id": 0,
                "id": "$project_id",
                "name": 1,
                "description": 1,
                "tags": 1,
                "is_default": {"$ifNull": ["$is_default", False]},
                "updated_at": 1,
                "documents": {
                    "$map": {
                        "input": "$documents",
                        "as": "doc",
                        "in": {
                            "document_id": "$$doc.document_id",
                            "filename": "$$doc.filename",
                            "size_bytes": "$$doc.size_bytes",
                            "created_at": "$$doc.created_at",
                            "status": "$$doc.status"
                        }
                    }
                }
            }}
        ]
        
        result = list(self._db.db["projects"].aggregate(pipeline))
        return result

    def delete_project(self, project_id: str, business_id: str) -> bool:
        """
        Delete a project and cascade-delete its associated documents.
        Default projects cannot be deleted.
        """
        project = self._db.find_one("projects", {"project_id": project_id, "business_id": business_id})
        
        if not project:
            return False

        if project.get("is_default"):
            raise ValueError("The default General project cannot be deleted.")
            
        # Cascade: delete all documents belonging to this project
        self._db.db["documents"].delete_many(
            {"project_id": project_id, "business_id": business_id}
        )
        
        self._db.delete_one("projects", {"project_id": project_id})
        
        logger.info("Project deleted", component="ProjectService", operation="delete_project", business_id=business_id, project_id=project_id)
        return True
