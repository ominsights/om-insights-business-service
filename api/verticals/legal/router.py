"""FastAPI routes for the Legal vertical."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)
from shared_layer.exceptions import api_handler

from .models import CreateLegalMatterRequest, MatterStatus, UpdateLegalMatterRequest

router = APIRouter()


@router.get("/matters")
@api_handler()
async def list_matters(
    status_filter: MatterStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, min_length=1, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    matters, total = container.service.list_matters(
        scope.business_id,
        status=status_filter.value if status_filter else None,
        query_text=q,
        page=page,
        page_size=page_size,
    )
    return {
        "success": True,
        "data": {
            "matters": matters,
            "total": total,
            "page": page,
            "page_size": page_size,
        },
    }


@router.post("/matters", status_code=status.HTTP_201_CREATED)
@api_handler()
async def create_matter(
    request: CreateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        matter = container.service.create_matter(scope.business_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"success": True, "data": {"matter": matter}}


@router.get("/matters/{matter_id}")
@api_handler()
async def get_matter(
    matter_id: str,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    matter = container.service.get_matter(scope.business_id, matter_id)
    if not matter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter": matter}}


@router.patch("/matters/{matter_id}")
@api_handler()
async def update_matter(
    matter_id: str,
    request: UpdateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        matter = container.service.update_matter(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not matter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter": matter}}


@router.delete("/matters/{matter_id}")
@api_handler()
async def delete_matter(
    matter_id: str,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    deleted = container.service.archive_matter(scope.business_id, matter_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter_id": matter_id}}
