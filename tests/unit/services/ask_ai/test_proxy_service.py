from types import SimpleNamespace

import pytest

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
from services.ask_ai.dependencies import AskAiDependencies
from services.ask_ai.record_context import RECORD_CONTEXT_VERSION
from services.ask_ai.types import AskAiIdentity, AskAiProxyServiceError
from tests.unit.support.fakes.ask_ai import (
    BusinessRepo as _BusinessRepo,
)
from tests.unit.support.fakes.ask_ai import (
    BusyQuerySessionService as _BusyQuerySessionService,
)
from tests.unit.support.fakes.ask_ai import (
    DeletedDuringPersistenceService as _DeletedDuringPersistenceService,
)
from tests.unit.support.fakes.ask_ai import (
    DocumentRepo as _DocumentRepo,
)
from tests.unit.support.fakes.ask_ai import (
    EntitlementService as _EntitlementService,
)
from tests.unit.support.fakes.ask_ai import (
    FailingContextEngine as _FailingContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    MissingClientSessionService as _MissingClientSessionService,
)
from tests.unit.support.fakes.ask_ai import (
    MissingOnScopeUpdateSessionService as _MissingOnScopeUpdateSessionService,
)
from tests.unit.support.fakes.ask_ai import (
    MissingQuerySessionService as _MissingQuerySessionService,
)
from tests.unit.support.fakes.ask_ai import (
    NonJsonContextEngine as _NonJsonContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    ProjectRepo as _ProjectRepo,
)
from tests.unit.support.fakes.ask_ai import (
    QuerySessionService as _QuerySessionService,
)
from tests.unit.support.fakes.ask_ai import (
    RaisingContextEngine as _RaisingContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    RateLimitService as _RateLimitService,
)
from tests.unit.support.fakes.ask_ai import (
    RecordingSuccessfulContextEngine as _SuccessfulContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    RecordMemoryMissThenStoredContextEngine as _RecordMemoryMissThenStoredContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    ReleaseFailingQuerySessionService as _ReleaseFailingQuerySessionService,
)
from tests.unit.support.fakes.ask_ai import (
    StoredRecordScopeSessionService as _StoredRecordScopeSessionService,
)
from tests.unit.support.fakes.ask_ai import (
    TimeoutContextEngine as _TimeoutContextEngine,
)
from tests.unit.support.fakes.ask_ai import (
    UsageService as _UsageService,
)
from tests.unit.support.fakes.ask_ai import (
    ask_ai_dependencies as _dependencies,
)
from tests.unit.support.fakes.ask_ai import (
    identity as _identity,
)


@pytest.mark.asyncio
async def test_execute_query_sanitizes_non_200_context_engine_payload():
    usage_service = _UsageService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_FailingContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=usage_service,
            chat_session_service=None,
        ),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="What does the order say?", session_id="sess_1"),
            identity=AskAiIdentity(
                business_id="biz_1",
                entitlement_user_id="user_1",
                ce_user_id="user_1",
                user_role="owner",
                user={"id": "user_1"},
            ),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail["code"] == "CE_ERROR"
    assert exc.value.detail["message"] == "Ask AI is temporarily unavailable. Please try again."
    assert exc.value.detail["session_id"] == "sess_1"
    assert exc.value.detail["scope_revision"] == 0
    assert ".py" not in str(exc.value.detail)
    assert "starlette" not in str(exc.value.detail).lower()
    assert usage_service.records == []


@pytest.mark.asyncio
async def test_execute_query_ce_failure_returns_canonical_session_recovery_context():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_FailingContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=_UsageService(),
            chat_session_service=_QuerySessionService(),
        ),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="What does the order say?", client_session_id="local_1"),
            identity=AskAiIdentity(
                business_id="biz_1",
                entitlement_user_id="user_1",
                ce_user_id="user_1",
                user_role="owner",
                user={"id": "user_1"},
            ),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail["code"] == "CE_ERROR"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert exc.value.detail["scope_revision"] == 0
    assert exc.value.detail["active_context"]["mode"] == "general"
    chat_service = service.dependencies.chat_session_service
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_rejects_missing_canonical_session_before_ce_call():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _MissingQuerySessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Continue", session_id="deleted_session"),
            identity=_identity(),
        )

    assert exc.value.status_code == 404
    assert exc.value.detail["code"] == "SESSION_NOT_FOUND"
    assert exc.value.detail["session_id"] == "deleted_session"


@pytest.mark.asyncio
async def test_execute_query_rejects_concurrent_query_for_same_session():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _BusyQuerySessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Second", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "SESSION_QUERY_IN_FLIGHT"
    assert exc.value.detail["session_id"] == "session_canonical"


@pytest.mark.asyncio
async def test_execute_query_releases_lock_when_scope_validation_fails():
    context_engine = _SuccessfulContextEngine()
    chat_service = _QuerySessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(context_engine, chat_service, docs={}),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(
                query="Use this missing document",
                session_id="session_canonical",
                selected_context={
                    "action": "replace",
                    "mode": "documents",
                    "documents": {"ids": ["missing-doc"]},
                },
            ),
            identity=_identity(),
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "INVALID_DOCUMENT_SCOPE"
    assert context_engine.payloads == []
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_releases_lock_when_scope_update_sees_deleted_session():
    chat_service = _MissingOnScopeUpdateSessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Continue", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 404
    assert exc.value.detail["code"] == "SESSION_NOT_FOUND"
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_requires_client_session_id_for_first_turn_session_create():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _MissingClientSessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Start without local id"),
            identity=_identity(),
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "CLIENT_SESSION_ID_REQUIRED"


@pytest.mark.asyncio
async def test_execute_query_returns_session_deleted_when_persistence_finds_missing_session():
    chat_service = _DeletedDuringPersistenceService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Slow answer", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 410
    assert exc.value.detail["code"] == "SESSION_DELETED"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_lock_release_failure_does_not_mask_success():
    chat_service = _ReleaseFailingQuerySessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), chat_service),
    )

    result = await service.execute_query(
        request=AskAiRequest(query="Successful answer", session_id="session_canonical"),
        identity=_identity(),
    )

    assert result.status_code == 200
    assert result.content["data"]["response"] == "Done."
    assert chat_service.calls
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_non_json_ce_failure_includes_session_recovery_context_and_releases_lock():
    chat_service = _QuerySessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_NonJsonContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Will CE return HTML?", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail["code"] == "CE_ERROR"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert exc.value.detail["active_context"]["mode"] == "general"
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_unexpected_ce_exception_includes_session_recovery_context_and_releases_lock():
    chat_service = _QuerySessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_RaisingContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="CE crashes", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail["code"] == "CE_UNAVAILABLE"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert exc.value.detail["active_context"]["mode"] == "general"
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_invalidates_record_memory_when_ce_hot_packet_misses():
    context_engine = _RecordMemoryMissThenStoredContextEngine()
    chat_service = _StoredRecordScopeSessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(
            context_engine,
            chat_service,
            scope_context_builder=lambda **kwargs: {
                "document_ids": ["doc-a"],
                "source_blocks": [
                    {
                        "source_type": "record_details",
                        "label": "Matter details",
                        "content": "Rebuilt matter details from Business Service.",
                        "count": 1,
                    }
                ],
                "source_coverage": {"linked_document_count": 1},
                "record": {"label": "Matter 1"},
            },
        ),
    )

    result = await service.execute_query(
        request=AskAiRequest(query="Explain that again", session_id="session_canonical"),
        identity=_identity(),
    )

    assert context_engine.payloads[0]["metadata"]["record_context_source"] == "stored_session_scope"
    assert "record_context" not in context_engine.payloads[0]
    assert context_engine.payloads[1]["metadata"]["record_context_source"] == "request_payload"
    assert context_engine.payloads[1]["record_context"]["source_blocks"][0]["content"] == (
        "Rebuilt matter details from Business Service."
    )
    record = result.content["data"]["active_context"]["record"]
    assert record["kind"] == "matter"
    assert record["record_context_hash"]
    assert record["record_context_version"] == RECORD_CONTEXT_VERSION
    assert "record_context_hash" not in chat_service.scope_updates[1]["record"]
    assert chat_service.scope_updates[-1]["record"] == record


@pytest.mark.asyncio
async def test_execute_query_clears_record_memory_on_ce_timeout():
    chat_service = _StoredRecordScopeSessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_TimeoutContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Explain that again", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 504
    assert exc.value.detail["code"] == "CE_TIMEOUT"
    assert "record_context_hash" not in exc.value.detail["active_context"]["record"]
    assert "record_context_hash" not in chat_service.scope_updates[-1]["record"]


@pytest.mark.asyncio
async def test_execute_query_empty_record_usage_is_not_document_scoped():
    usage_service = _UsageService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_SuccessfulContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=usage_service,
            chat_session_service=_QuerySessionService(),
            scope_context_builder=lambda **kwargs: {
                "document_ids": [],
                "source_blocks": [],
                "source_coverage": {"linked_document_count": 0},
                "record": {"label": "Matter 1"},
            },
        ),
    )

    result = await service.execute_query(
        request=AskAiRequest(
            query="What is this matter about?",
            client_session_id="local_1",
            selected_context={
                "action": "replace",
                "mode": "record",
                "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
            },
        ),
        identity=_identity(),
    )

    assert result.status_code == 200
    assert result.content["data"]["active_context"]["mode"] == "record"
    assert usage_service.records[-1]["metadata"]["record_scoped"] is True
    assert usage_service.records[-1]["metadata"]["document_scoped"] is False
