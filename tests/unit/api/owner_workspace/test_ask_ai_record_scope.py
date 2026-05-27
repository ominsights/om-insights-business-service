from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import _strip_client_tool_stage_deadline_policy
from services.ask_ai.document_scope import _resolve_single_document_scope
from services.ask_ai.record_scope import (
    _append_record_scope_metadata,
    _apply_record_scope,
    _derive_scope_mode,
    _ensure_scoped_session_has_record_scope,
    _ensure_supported_record_scope,
)
from services.verticals.dispatch.record_scope import RecordScopeResolutionError


class _FakeLegalService:
    def __init__(self, document_ids):
        self.document_ids = document_ids

    def build_record_context(self, business_id, record_id):
        del business_id
        return {
            "record_id": record_id,
            "document_ids": self.document_ids,
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": "Matter: A v B\nRespondents:\n1. Alpha\n2. Beta",
                    "count": 1,
                }
            ],
            "source_coverage": {
                "linked_document_count": len(self.document_ids),
                "timeline_event_count": 3,
                "verified_obligation_count": 2,
            },
            "record": {"label": "A v B"},
        }


class _FakeUnavailableResolver:
    def build_record_context(self, business_id, record_id):
        del business_id, record_id
        raise RecordScopeResolutionError(
            code="UNSUPPORTED_RECORD_SCOPE",
            message="This record scope is not supported for Ask AI.",
            status_code=400,
            status="unsupported_scope",
        )


class _FakeDocumentRepo:
    def find_by_id(self, document_id, business_id):
        del business_id
        if document_id in {"doc-selected", "doc-extra"}:
            return {"document_id": document_id, "filename": f"{document_id}.pdf"}
        return None

    def find_by_ids(self, business_id, document_ids):
        del business_id
        return [
            {"document_id": document_id, "filename": f"{document_id}.pdf"}
            for document_id in document_ids
            if document_id in {"doc-selected", "doc-extra"}
        ]

    def search_by_filename(self, business_id, filename, limit=5):
        del business_id, limit
        if filename == "selected.pdf":
            return [{"document_id": "doc-selected", "filename": "selected.pdf"}]
        return []

    def find_by_project(self, project_id, business_id):
        del business_id
        if project_id == "project-a":
            return [
                {"document_id": "doc-a", "filename": "alpha.pdf", "status": "processed"},
                {"document_id": "doc-a", "filename": "alpha-copy.pdf", "status": "processed"},
                {"document_id": "doc-b", "filename": "beta.pdf", "status": "completed"},
            ]
        return []


class _FakeProjectRepo:
    def find_by_id(self, project_id, business_id):
        del business_id
        if project_id == "project-a":
            return {"project_id": project_id, "name": "Project A", "description": "Scoped project"}
        if project_id == "project-details":
            return {"project_id": project_id, "name": "Project Details", "description": "Only metadata"}
        if project_id == "project-empty":
            return {"project_id": project_id, "name": "Empty Project"}
        return None


class _FakeContainer:
    document_repo = _FakeDocumentRepo()
    project_repo = _FakeProjectRepo()


def _record_scope_builder(document_ids):
    service = _FakeLegalService(document_ids)

    def _builder(**kwargs):
        return service.build_record_context(kwargs["business_id"], kwargs["record_id"])

    return _builder


def test_single_filename_scope_requires_explicit_origin():
    ce_body = {
        "query": "general legal question",
        "document_filenames": ["selected.pdf"],
        "metadata": {},
    }

    _resolve_single_document_scope(_FakeContainer(), "biz-1", ce_body)

    assert "document_filenames" not in ce_body
    assert "filters" not in ce_body


def test_browser_ask_ai_strips_client_tool_stage_deadline_policy():
    ce_body = {
        "query": "analyze this",
        "metadata": {
            "execution_policy": {
                "max_tool_calls": 3,
                "tool_stage_deadline_seconds": 75,
            }
        },
    }

    _strip_client_tool_stage_deadline_policy(ce_body)

    assert ce_body["metadata"]["execution_policy"] == {"max_tool_calls": 3}


def test_single_filename_scope_resolves_when_origin_is_explicit():
    ce_body = {
        "query": "summarize selected.pdf",
        "document_filenames": ["selected.pdf"],
        "metadata": {"document_scope_origin": "selected_document"},
    }

    _resolve_single_document_scope(_FakeContainer(), "biz-1", ce_body)

    assert ce_body["filters"] == {"document_id": "doc-selected"}


def test_generic_record_scope_overrides_client_supplied_document_filters():
    request = AskAiRequest(
        query="What did the last order say?",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
        filters={
            "document_id": "doc-outside-single",
            "document_ids": ["doc-outside-list"],
            "matter_id": "matter-outside",
            "project_id": "project-outside",
        },
        metadata={
            "kb_entry_ids": ["kb-outside"],
            "project_id": "project-outside",
            "project_scope": {"linked_document_count": 99},
            "retrieval_query": "malicious rewritten search",
            "scope_mode": "workspace_search",
            "idempotency_key_present": True,
        },
        document_filenames=["outside.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_record_scope_builder(["doc-a", "doc-a", "doc-b"]),
    )

    assert result["document_ids"] == ["doc-a", "doc-b"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-b"]}
    assert ce_body["session_id"] == "record_chat_legal_matter_matter-a"
    assert ce_body["metadata"]["effective_session_id"] == "record_chat_legal_matter_matter-a"
    assert ce_body["active_tools"] == []
    assert "document_filenames" not in ce_body
    assert ce_body["query"] == "What did the last order say?"
    assert ce_body["record_context"]["source_blocks"][0]["source_type"] == "record_details"
    assert "2. Beta" in ce_body["record_context"]["source_blocks"][0]["content"]
    assert ce_body["metadata"]["scope_mode"] == "record"
    assert ce_body["metadata"]["record_scope"] == {"domain": "legal", "kind": "matter", "id": "matter-a"}
    assert ce_body["metadata"]["record_scope_context"]["linked_document_count"] == 2
    assert ce_body["metadata"]["retrieval_query"] == "What did the last order say?"
    assert ce_body["metadata"]["kb_entry_ids"] == ["kb-outside"]
    assert "matter_scope" not in ce_body["metadata"]
    assert "project_scope" not in ce_body["metadata"]
    assert ce_body["metadata"]["idempotency_key_present"] is True


def test_record_chat_session_without_record_scope_is_rejected():
    request = AskAiRequest(
        query="Who is respondent 2?",
        session_id="record_chat_legal_matter_matter-a",
    )

    with pytest.raises(Exception) as exc_info:
        _ensure_scoped_session_has_record_scope(request)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "RECORD_SCOPE_REQUIRED_FOR_SCOPED_SESSION"


def test_record_scope_marks_mismatched_session_id_as_corrected():
    request = AskAiRequest(
        query="Who is respondent 2?",
        session_id="session_wrong",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_record_scope_builder([]),
    )

    assert ce_body["session_id"] == "record_chat_legal_matter_matter-a"
    assert ce_body["metadata"]["effective_session_id"] == "record_chat_legal_matter_matter-a"
    assert ce_body["metadata"]["session_id_corrected"] is True
    assert result["effective_session_id"] == "record_chat_legal_matter_matter-a"
    assert result["requested_session_id"] == "session_wrong"
    assert result["session_id_corrected"] is True


def test_record_scope_preserves_user_selected_kb_metadata():
    request = AskAiRequest(
        query="Use this matter with a client-supplied KB entry.",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
        metadata={
            "kb_entry_ids": ["kb-browser"],
            "knowledge_base_entry_ids": ["kb-browser-alt"],
        },
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_record_scope_builder(["doc-a"]),
    )

    assert ce_body["metadata"]["kb_entry_ids"] == ["kb-browser"]
    assert ce_body["metadata"]["knowledge_base_entry_ids"] == ["kb-browser-alt"]


def test_browser_request_rejects_legacy_scope_selectors():
    with pytest.raises(ValidationError):
        AskAiRequest(query="What did the last order say?", matter_id="matter-a")

    with pytest.raises(ValidationError):
        AskAiRequest(query="What is in this project?", project_id="project-a")


def test_browser_request_rejects_client_owned_identity_and_plan_fields():
    for field in ("business_id", "user_id", "domain", "tier"):
        with pytest.raises(ValidationError):
            AskAiRequest(query="hello", **{field: "client-supplied"})


def test_browser_request_rejects_client_supplied_record_context():
    with pytest.raises(ValidationError):
        AskAiRequest(
            query="Who is respondent 2?",
            record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
            record_context={"source_blocks": []},
        )


def test_unsupported_generic_record_scope_is_rejected_before_ce_call():
    request = AskAiRequest(
        query="What needs review?",
        record_scope={"domain": "ca", "kind": "engagement", "id": "eng-1"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    with pytest.raises(Exception) as exc_info:
        _apply_record_scope(
            business_id="biz-1",
            request=request,
            ce_body=ce_body,
            scope_context_builder=lambda **kwargs: _FakeUnavailableResolver().build_record_context(
                kwargs["business_id"], kwargs["record_id"]
            ),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "UNSUPPORTED_RECORD_SCOPE"


def test_invalid_record_scope_shape_is_rejected():
    request = SimpleNamespace(record_scope=SimpleNamespace(domain="legal", kind="matter", id=""))

    with pytest.raises(Exception) as exc_info:
        _ensure_supported_record_scope(request)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "INVALID_RECORD_SCOPE"


def test_record_scope_preserves_selected_tools_and_explicit_document_context():
    request = AskAiRequest(
        query="Review this with a risk tool",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
        active_tools=["risk_review", "document_search", "risk_review"],
        filters={"document_id": "doc-extra"},
        metadata={"document_scope_origin": "selected_document"},
        document_filenames=["doc-extra.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
        scope_context_builder=_record_scope_builder(["doc-a"]),
    )

    assert result["document_ids"] == ["doc-a", "doc-extra"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-extra"]}
    assert ce_body["active_tools"] == ["risk_review", "document_search"]
    assert "document_filenames" not in ce_body
    assert ce_body["metadata"]["explicit_document_ids"] == ["doc-extra"]
    assert ce_body["query"] == "Review this with a risk tool"
    assert ce_body["metadata"]["additional_document_context"] is True


def test_record_scope_rejects_unowned_explicit_document_context():
    request = AskAiRequest(
        query="Review this with another doc",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
        active_tools=["risk_review"],
        filters={"document_id": "doc-outside"},
        metadata={"document_scope_origin": "selected_document"},
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
        scope_context_builder=_record_scope_builder(["doc-a"]),
    )

    assert result["document_ids"] == ["doc-a"]
    assert ce_body["filters"] == {"document_ids": ["doc-a"]}
    assert ce_body["active_tools"] == ["risk_review"]
    assert "explicit_document_ids" not in ce_body["metadata"]


def test_record_scope_with_empty_document_scope_calls_ce_when_record_context_exists():
    request = AskAiRequest(
        query="What happened?",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-empty"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body["request_id"] = "req-1"

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_record_scope_builder([]),
    )

    assert result["scope_mode"] == "empty_record"
    assert ce_body["filters"] == {"document_ids": []}
    assert ce_body["metadata"]["scope_mode"] == "empty_record"
    assert "empty_payload" not in result
    assert ce_body["record_context"]["source_blocks"][0]["source_type"] == "record_details"


def test_record_scope_with_no_usable_context_returns_safe_payload():
    request = AskAiRequest(
        query="What happened?",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-empty"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body["request_id"] = "req-1"

    def _empty_builder(**kwargs):
        del kwargs
        return {"document_ids": [], "source_blocks": [], "source_coverage": {}, "record": {"label": "Empty"}}

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_empty_builder,
    )

    payload = result["empty_payload"]
    assert result["scope_mode"] == "empty_record"
    assert ce_body["filters"] == {"document_ids": []}
    assert ce_body["metadata"]["scope_mode"] == "empty_record"
    assert payload["success"] is True
    assert payload["data"]["tools_used"] == []
    assert payload["data"]["sources"] == []
    assert payload["data"]["structured_data"]["record_scope"]["linked_document_count"] == 0
    assert payload["data"]["context_strategy"]["actual"]["answer_basis"] == "no_record_context"
    assert payload["data"]["execution_warnings"][0]["code"] == "RECORD_SCOPE_EMPTY"


def test_project_record_scope_uses_generic_record_contract():
    request = AskAiRequest(
        query="Summarize this project",
        record_scope={"domain": "workspace", "kind": "project", "id": "project-a"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    assert result["document_ids"] == ["doc-a", "doc-b"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-b"]}
    assert ce_body["session_id"] == "record_chat_workspace_project_project-a"
    assert ce_body["metadata"]["scope_mode"] == "record"
    assert ce_body["metadata"]["record_scope"] == {"domain": "workspace", "kind": "project", "id": "project-a"}
    assert ce_body["metadata"]["record_scope_context"]["label"] == "Project A"
    assert ce_body["query"] == "Summarize this project"
    assert ce_body["record_context"]["source_blocks"][0]["source_type"] == "record_details"


def test_project_record_scope_with_details_and_no_documents_calls_ce():
    request = AskAiRequest(
        query="What is this project about?",
        record_scope={"domain": "workspace", "kind": "project", "id": "project-details"},
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    assert result["scope_mode"] == "empty_record"
    assert "empty_payload" not in result
    assert ce_body["filters"] == {"document_ids": []}
    assert ce_body["record_context"]["source_blocks"][0]["label"] == "Project details"


def test_project_record_scope_with_no_documents_returns_safe_payload():
    request = AskAiRequest(
        query="What is in this project?",
        record_scope={"domain": "workspace", "kind": "project", "id": "project-empty"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body["request_id"] = "req-1"

    result = _apply_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    payload = result["empty_payload"]
    assert result["scope_mode"] == "empty_record"
    assert payload["success"] is True
    assert payload["data"]["tools_used"] == []
    assert payload["data"]["structured_data"]["record_scope"]["kind"] == "project"
    assert payload["data"]["context_strategy"]["actual"]["answer_basis"] == "no_record_context"
    assert payload["data"]["execution_warnings"][0]["code"] == "RECORD_SCOPE_EMPTY"


def test_project_record_scope_unknown_project_is_404():
    request = AskAiRequest(
        query="Nope",
        record_scope={"domain": "workspace", "kind": "project", "id": "missing-project"},
    )
    ce_body = request.model_dump(exclude_none=True)

    with pytest.raises(Exception) as exc_info:
        _apply_record_scope(
            business_id="biz-1",
            request=request,
            ce_body=ce_body,
            container=_FakeContainer(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["code"] == "PROJECT_NOT_FOUND"


def test_scope_mode_derivation_for_non_record_requests():
    assert _derive_scope_mode({"query": "hello"}) == "general"

    document_body = {"filters": {"document_id": "doc-a"}, "metadata": {}}
    assert _derive_scope_mode(document_body) == "document"
    assert document_body["metadata"]["scope_mode"] == "document"

    empty_body = {"filters": {"document_ids": []}, "metadata": {}}
    assert _derive_scope_mode(empty_body) == "empty_record"

    tool_body = {"active_tools": ["document_search"], "metadata": {}}
    assert _derive_scope_mode(tool_body) == "workspace_search"
    assert tool_body["metadata"]["workspace_search_intent"] is True

    intent_body = {"metadata": {"workspace_search_intent": True}}
    assert _derive_scope_mode(intent_body) == "workspace_search"


def test_record_scope_metadata_is_preserved_in_structured_data():
    payload = {
        "success": True,
        "data": {
            "response": "Answer",
            "structured_data": {"existing": True},
            "context_strategy": {"actual": {"scope_mode": "record"}},
        },
    }

    _append_record_scope_metadata(
        payload,
        {"kind": "matter", "linked_document_count": 2},
        effective_session_id="record_chat_legal_matter_matter-a",
    )

    assert payload["data"]["structured_data"]["existing"] is True
    assert payload["data"]["structured_data"]["record_scope"] == {"kind": "matter", "linked_document_count": 2}
    assert payload["data"]["structured_data"]["effective_session_id"] == "record_chat_legal_matter_matter-a"
    assert payload["data"]["context_strategy"]["actual"]["effective_session_id"] == "record_chat_legal_matter_matter-a"
