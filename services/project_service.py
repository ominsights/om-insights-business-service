"""
Project Service
================

Service for project/workspace management.
Groups documents securely under a business ID.
"""

import sys

sys.path.insert(0, '..')

import uuid
from datetime import datetime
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
    
    def create_project(self, business_id: str, name: str, description: str = "", tags: List[str] = None) -> Dict[str, Any]:
        """
        Create a new project.
        """
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.utcnow().isoformat()
        
        project = {
            "_id": project_id,
            "project_id": project_id,
            "business_id": business_id,
            "name": name,
            "description": description,
            "tags": tags or [],
            "created_at": now,
            "updated_at": now
        }
        
        self._db.insert_one("projects", project)
        logger.info("Project created", component="ProjectService", operation="create_project", business_id=business_id, project_id=project_id)
        
        return project
        
    def list_projects_with_documents(self, business_id: str) -> List[Dict[str, Any]]:
        """
        Get all projects for a business with their nested documents.
        Uses a single MongoDB $lookup aggregation for O(1) server-side join.
        """
        pipeline = [
            {"$match": {"business_id": business_id}},
            {"$sort": {"updated_at": -1}},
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
        """
        project = self._db.find_one("projects", {"project_id": project_id, "business_id": business_id})
        
        if not project:
            return False
            
        # Cascade: delete all documents belonging to this project
        self._db.db["documents"].delete_many(
            {"project_id": project_id, "business_id": business_id}
        )
        
        self._db.delete_one("projects", {"project_id": project_id})
        
        logger.info("Project deleted", component="ProjectService", operation="delete_project", business_id=business_id, project_id=project_id)
        return True
