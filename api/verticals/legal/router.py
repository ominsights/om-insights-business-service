"""FastAPI routes for the Legal vertical."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from shared_layer.exceptions import api_handler

from api.verticals.legal.adapters import LegalProviderError
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)

from .models import (
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    EcourtsCnrProofRequest,
    EcourtsOrderTextProofRequest,
    EcourtsSearchProofRequest,
    ImportLegalMatterPreviewRequest,
    IndianKanoonDocumentProofRequest,
    IndianKanoonSearchProofRequest,
    LinkLegalMatterDocumentsRequest,
    MatterStatus,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
)

router = APIRouter()

UUID_PATH_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
MatterId = Annotated[str, Path(pattern=UUID_PATH_PATTERN)]
ActionId = Annotated[str, Path(pattern=UUID_PATH_PATTERN)]
ChangeId = Annotated[str, Path(pattern=UUID_PATH_PATTERN)]
PacketId = Annotated[str, Path(pattern=UUID_PATH_PATTERN)]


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
    matter_id: MatterId,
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
    matter_id: MatterId,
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
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    deleted = container.service.archive_matter(scope.business_id, matter_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter_id": matter_id}}


@router.post("/matters/{matter_id}/documents/link")
@api_handler()
async def link_matter_documents(
    matter_id: MatterId,
    request: LinkLegalMatterDocumentsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        matter = container.service.link_documents(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"matter": matter}}


@router.post("/matters/import-cnr/preview")
@api_handler()
async def preview_import_from_cnr(
    request: ImportLegalMatterPreviewRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.preview_import_from_cnr(scope.business_id, request)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/confirm", status_code=status.HTTP_201_CREATED)
@api_handler()
async def confirm_import_from_cnr(
    request: ConfirmLegalMatterImportRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = container.service.confirm_import_from_snapshot(scope.business_id, request)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.get("/matters/{matter_id}/source-snapshot")
@api_handler()
async def get_matter_source_snapshot(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        snapshot = container.service.get_source_snapshot(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"source_snapshot": snapshot.model_dump(mode="json")}}


@router.get("/matters/{matter_id}/timeline")
@api_handler()
async def list_matter_timeline(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        timeline = container.service.list_timeline(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"timeline_events": timeline}}


@router.get("/matters/{matter_id}/obligations")
@api_handler()
async def list_matter_obligations(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligations = container.service.list_obligations(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligations": obligations}}


@router.post("/matters/{matter_id}/obligations/{action_id}/review")
@api_handler()
async def review_matter_obligation(
    matter_id: MatterId,
    action_id: ActionId,
    request: ReviewLegalObligationRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.review_obligation(
            scope.business_id,
            matter_id,
            action_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.get("/matters/{matter_id}/change-signals")
@api_handler()
async def list_matter_change_signals(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        change_signals = container.service.list_change_signals(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"change_signals": change_signals}}


@router.patch("/matters/{matter_id}/change-signals/{change_id}")
@api_handler()
async def review_matter_change_signal(
    matter_id: MatterId,
    change_id: ChangeId,
    request: ReviewLegalChangeSignalRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        change_signal = container.service.review_change_signal(
            scope.business_id,
            matter_id,
            change_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"change_signal": change_signal}}


@router.post("/matters/{matter_id}/readiness/prepare")
@api_handler()
async def prepare_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.prepare_readiness_packet(
            scope.business_id,
            matter_id,
            generated_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/latest")
@api_handler()
async def get_latest_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.get_latest_readiness_packet(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if not packet:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Readiness packet not found")
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/{packet_id}")
@api_handler()
async def get_matter_readiness_packet(
    matter_id: MatterId,
    packet_id: PacketId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.get_readiness_packet(scope.business_id, matter_id, packet_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if not packet:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Readiness packet not found")
    return {"success": True, "data": {"packet": packet}}


@router.post("/provider-proofs/ecourts/cnr")
@api_handler()
async def proof_ecourts_case_by_cnr(
    request: EcourtsCnrProofRequest,
    include_raw: bool = Query(default=False),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.proof_ecourts_case_by_cnr(
            scope.business_id,
            request,
            include_raw=include_raw,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/provider-proofs/ecourts/search")
@api_handler()
async def proof_ecourts_search(
    request: EcourtsSearchProofRequest,
    include_raw: bool = Query(default=False),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.proof_ecourts_search(
            scope.business_id,
            request,
            include_raw=include_raw,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/provider-proofs/ecourts/order-text")
@api_handler()
async def proof_ecourts_order_text(
    request: EcourtsOrderTextProofRequest,
    include_raw: bool = Query(default=False),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.proof_ecourts_order_text(
            scope.business_id,
            request,
            include_raw=include_raw,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/provider-proofs/indian-kanoon/search")
@api_handler()
async def proof_indian_kanoon_search(
    request: IndianKanoonSearchProofRequest,
    include_raw: bool = Query(default=False),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.proof_indian_kanoon_search(
            scope.business_id,
            request,
            include_raw=include_raw,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/provider-proofs/indian-kanoon/document")
@api_handler()
async def proof_indian_kanoon_document(
    request: IndianKanoonDocumentProofRequest,
    include_raw: bool = Query(default=False),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.proof_indian_kanoon_document(
            scope.business_id,
            request,
            include_raw=include_raw,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


def _provider_http_exception(exc: LegalProviderError) -> HTTPException:
    detail = {
        "code": exc.code,
        "message": exc.message,
        "provider": exc.provider,
    }
    if exc.retry_after_seconds is not None:
        detail["retry_after_seconds"] = exc.retry_after_seconds
    return HTTPException(status_code=exc.status_code, detail=detail)
