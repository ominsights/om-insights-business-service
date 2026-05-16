"""Business-owner project workspace routes."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.user.dependencies import get_project_service
from services.documents.project_service import ProjectService

router = APIRouter(prefix="/businesses", tags=["business-projects"])


class CreateProjectRequest(BaseModel):
    """Request body for owner-created project workspaces."""

    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)


@router.get(
    "/me/projects/with-documents",
    summary="List projects with documents",
    description="List all projects and their associated documents for the current business.",
)
@api_handler()
async def list_projects_with_documents(
    current_user: dict = Depends(get_current_user),
    service: ProjectService = Depends(get_project_service),
    documents_limit: Optional[int] = Query(None, ge=0, le=25),
):
    """List projects and nested documents for current business."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    return {
        "success": True,
        "data": service.list_projects_with_documents(
            business_id=business_id, documents_limit=documents_limit
        ),
    }


@router.post(
    "/me/projects",
    status_code=status.HTTP_201_CREATED,
    summary="Create project",
    description="Create a new project workspace.",
)
@api_handler()
async def create_project(
    request: CreateProjectRequest,
    current_user: dict = Depends(get_current_user),
    service: ProjectService = Depends(get_project_service),
):
    """Create a new project."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    result = service.create_project(
        business_id=business_id,
        name=request.name,
        description=request.description,
        tags=request.tags,
    )
    return {"success": True, "data": result}


@router.delete(
    "/me/projects/{project_id}",
    summary="Delete project",
    description="Delete a project workspace.",
)
@api_handler()
async def delete_project(
    project_id: str,
    current_user: dict = Depends(get_current_user),
    service: ProjectService = Depends(get_project_service),
):
    """Delete a project workspace."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    try:
        deleted = service.delete_project(project_id, business_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "CANNOT_DELETE_DEFAULT", "message": str(exc)},
        )
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Project not found"},
        )
    return {"success": True, "message": "Project deleted"}
