"""FastAPI routes for the Legal vertical."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from shared_layer.exceptions import api_handler

from api.v1.business_mode.dependencies import BusinessModeScope
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.guards import check_entitlement, record_entitled_usage
from api.verticals.legal.adapters import LegalProviderError
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)

from .models import (
    AugmentLegalReadinessRequest,
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    EcourtsCnrProofRequest,
    EcourtsSearchProofRequest,
    ExtractLegalObligationsRequest,
    ImportLegalMatterPreviewRequest,
    IndianKanoonDocumentProofRequest,
    IndianKanoonSearchProofRequest,
    LegalReadinessPacketFeedbackRequest,
    LinkLegalMatterDocumentsRequest,
    LinkLegalObligationProofDocumentsRequest,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
    MatterStatus,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
)
from .service import ACTIVE_MATTER_LIMIT_STATUSES

router = APIRouter()

OPAQUE_ID_PATH_PATTERN = r"^[A-Za-z0-9_-]{3,96}$"
MatterId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
ActionId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
ChangeId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
PacketId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
DocumentId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
TimelineEventId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]


def _business_mode_scope(scope: LegalScope) -> BusinessModeScope:
    return BusinessModeScope.from_user(scope.user, business_id=scope.business_id, user_id=scope.user_id)


def _counts_against_active_matter_limit(status_value: MatterStatus | str | None) -> bool:
    value = status_value.value if isinstance(status_value, MatterStatus) else status_value
    return str(value or "").strip().lower() in ACTIVE_MATTER_LIMIT_STATUSES


def _is_system_managed_matter_status(status_value: MatterStatus | str | None) -> bool:
    value = status_value.value if isinstance(status_value, MatterStatus) else status_value
    return str(value or "").strip().lower() == MatterStatus.inactive_over_limit.value


def _reject_system_managed_matter_status(status_value: MatterStatus | str | None) -> None:
    if not _is_system_managed_matter_status(status_value):
        return
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={
            "code": "SYSTEM_MANAGED_MATTER_STATUS",
            "message": "This matter status is managed by plan enforcement.",
        },
    )


def _activates_matter_capacity(
    current_status: MatterStatus | str | None,
    requested_status: MatterStatus | str | None,
) -> bool:
    current_value = current_status.value if isinstance(current_status, MatterStatus) else current_status
    return (
        requested_status is not None
        and str(current_value or "").strip().lower() != MatterStatus.inactive_over_limit.value
        and not _counts_against_active_matter_limit(current_status)
        and _counts_against_active_matter_limit(requested_status)
    )


@router.get("/matters")
@api_handler()
def list_matters(
    status_filter: MatterStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, min_length=1, max_length=120),
    date_filter: Literal["today", "week", "this_month", "next_month"] | None = Query(default=None, alias="date"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    matters, total = container.service.list_matters(
        scope.business_id,
        status=status_filter.value if status_filter else None,
        query_text=q,
        date_filter=date_filter,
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


@router.get("/dashboard-summary")
@api_handler()
def get_dashboard_summary(
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    summary = container.service.get_dashboard_summary(scope.business_id)
    return {"success": True, "data": {"summary": summary}}


@router.post("/matters", status_code=status.HTTP_201_CREATED)
@api_handler()
def create_matter(
    request: CreateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    _reject_system_managed_matter_status(request.status)
    should_count_active_matter = _counts_against_active_matter_limit(request.status)
    if should_count_active_matter:
        check_entitlement(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    try:
        matter = container.service.create_matter(scope.business_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if should_count_active_matter:
        record_entitled_usage(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    return {"success": True, "data": {"matter": matter}}


@router.get("/matters/{matter_id}")
@api_handler()
def get_matter(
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
def update_matter(
    matter_id: MatterId,
    request: UpdateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    should_count_active_matter = False
    if request.status is not None:
        _reject_system_managed_matter_status(request.status)
        current_matter = container.service.get_matter(scope.business_id, matter_id)
        if not current_matter:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
        should_count_active_matter = _activates_matter_capacity(current_matter.get("status"), request.status)
        if should_count_active_matter:
            check_entitlement(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    try:
        matter = container.service.update_matter(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if not matter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    if should_count_active_matter:
        record_entitled_usage(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    return {"success": True, "data": {"matter": matter}}


@router.delete("/matters/{matter_id}")
@api_handler()
def delete_matter(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        deleted = container.service.delete_matter(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter_id": matter_id, "deleted": True}}


@router.post("/matters/{matter_id}/documents/link")
@api_handler()
def link_matter_documents(
    matter_id: MatterId,
    request: LinkLegalMatterDocumentsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    check_entitlement(action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=business_mode_scope)
    try:
        matter = container.service.link_documents(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    record_entitled_usage(action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=business_mode_scope)
    return {"success": True, "data": {"matter": matter}}


@router.post("/matters/{matter_id}/check-updates")
@api_handler()
async def check_matter_updates(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.check_for_updates(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/preview")
@api_handler()
async def preview_import_from_cnr(
    request: ImportLegalMatterPreviewRequest,
    response: Response,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.preview_import_from_cnr(scope.business_id, request)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if getattr(result, "status", None) in {"refresh_requested", "refresh_pending"}:
        response.status_code = status.HTTP_202_ACCEPTED
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/confirm", status_code=status.HTTP_201_CREATED)
@api_handler()
def confirm_import_from_cnr(
    request: ConfirmLegalMatterImportRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    should_count_active_matter = request.matter is None or _counts_against_active_matter_limit(request.matter.status)
    if should_count_active_matter:
        check_entitlement(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    try:
        result = container.service.confirm_import_from_snapshot(scope.business_id, request)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    if _counts_against_active_matter_limit(result.matter.status):
        record_entitled_usage(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=business_mode_scope)
    return {"success": True, "data": result.model_dump(mode="json")}


@router.get("/matters/{matter_id}/source-snapshot")
@api_handler()
def get_matter_source_snapshot(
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
def list_matter_timeline(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        timeline = container.service.list_timeline(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"timeline_events": timeline}}


@router.post("/matters/{matter_id}/timeline/{event_id}/document")
@api_handler()
def link_timeline_document(
    matter_id: MatterId,
    event_id: TimelineEventId,
    request: LinkLegalTimelineDocumentRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    check_entitlement(action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=business_mode_scope)
    try:
        event = container.service.link_timeline_document(scope.business_id, matter_id, event_id, request)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    record_entitled_usage(action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=business_mode_scope)
    return {"success": True, "data": {"timeline_event": event}}


@router.delete("/matters/{matter_id}/timeline/{event_id}/documents/{document_id}")
@api_handler()
def unlink_timeline_document(
    matter_id: MatterId,
    event_id: TimelineEventId,
    document_id: str,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        event = container.service.unlink_timeline_document(
            scope.business_id,
            matter_id,
            event_id,
            document_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"timeline_event": event}}


@router.get("/matters/{matter_id}/obligations")
@api_handler()
def list_matter_obligations(
    matter_id: MatterId,
    include_dismissed: bool = Query(
        False, description="Include dismissed/restorable obligation candidates for audit views."
    ),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligations = container.service.list_obligations(
            scope.business_id,
            matter_id,
            include_dismissed=include_dismissed,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligations": obligations}}


@router.post("/matters/{matter_id}/obligations/extract")
@api_handler()
def extract_matter_obligations(
    matter_id: MatterId,
    request: ExtractLegalObligationsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    decision = check_entitlement(action_key=ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value, scope=business_mode_scope)
    try:
        result = container.service.extract_obligations_from_orders(
            scope.business_id,
            matter_id,
            request,
            requested_by=scope.user_id,
            plan_code=decision.current_plan,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    record_entitled_usage(
        action_key=ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value,
        scope=business_mode_scope,
    )
    return {"success": True, "data": {"extraction_run": result.model_dump(mode="json")}}


@router.post("/matters/{matter_id}/obligations/{action_id}/review")
@api_handler()
def review_matter_obligation(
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


@router.patch("/matters/{matter_id}/obligations/{action_id}")
@api_handler()
def patch_matter_obligation(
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


@router.post("/matters/{matter_id}/obligations/{action_id}/restore")
@api_handler()
def restore_matter_obligation(
    matter_id: MatterId,
    action_id: ActionId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.restore_obligation(
            scope.business_id,
            matter_id,
            action_id,
            restored_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.post("/matters/{matter_id}/obligations/{action_id}/proof-documents")
@api_handler()
def link_matter_obligation_proof_documents(
    matter_id: MatterId,
    action_id: ActionId,
    request: LinkLegalObligationProofDocumentsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.link_obligation_proof_documents(
            scope.business_id,
            matter_id,
            action_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.delete("/matters/{matter_id}/obligations/{action_id}/proof-documents/{document_id}")
@api_handler()
def unlink_matter_obligation_proof_document(
    matter_id: MatterId,
    action_id: ActionId,
    document_id: DocumentId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.unlink_obligation_proof_document(
            scope.business_id,
            matter_id,
            action_id,
            document_id,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.post("/matters/{matter_id}/timeline/post-hearing")
@api_handler()
def log_matter_hearing_outcome(
    matter_id: MatterId,
    request: LogLegalHearingOutcomeRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = container.service.log_hearing_outcome(
            scope.business_id,
            matter_id,
            request,
            created_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.get("/matters/{matter_id}/change-signals")
@api_handler()
def list_matter_change_signals(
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
def review_matter_change_signal(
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
def prepare_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    check_entitlement(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=business_mode_scope)
    try:
        packet = container.service.prepare_readiness_packet(
            scope.business_id,
            matter_id,
            generated_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    record_entitled_usage(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=business_mode_scope)
    return {"success": True, "data": {"packet": packet}}


@router.post("/matters/{matter_id}/readiness/augment")
@api_handler()
def augment_matter_readiness_packet(
    matter_id: MatterId,
    request: AugmentLegalReadinessRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    business_mode_scope = _business_mode_scope(scope)
    decision = check_entitlement(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=business_mode_scope)
    try:
        packet = container.service.augment_readiness_packet(
            scope.business_id,
            matter_id,
            request,
            generated_by=scope.user_id,
            plan_code=decision.current_plan,
        )
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/latest")
@api_handler()
def get_latest_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.get_latest_readiness_packet(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise _provider_http_exception(exc) from exc
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/{packet_id}")
@api_handler()
def get_matter_readiness_packet(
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


@router.patch("/matters/{matter_id}/readiness/{packet_id}/feedback")
@api_handler()
def submit_readiness_packet_feedback(
    matter_id: MatterId,
    packet_id: PacketId,
    request: LegalReadinessPacketFeedbackRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    updated = container.readiness_repository.update_feedback(
        scope.business_id,
        matter_id,
        packet_id,
        missed_important=request.missed_important,
        feedback_text=request.feedback_text,
        feedback_by=scope.user_id,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Readiness packet not found")
    return {"success": True, "data": {"packet": updated}}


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
