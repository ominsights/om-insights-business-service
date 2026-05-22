import pytest

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import (
    AskAiProxyServiceError,
    _append_matter_scope_metadata,
    _append_project_scope_metadata,
    _apply_matter_record_scope,
    _apply_project_record_scope,
    _ensure_supported_record_scope,
    _resolve_single_document_scope,
    _strip_client_tool_stage_deadline_policy,
)
from services.verticals.dispatch.record_scope import RecordScopeResolutionError


class _FakeLegalService:
    def __init__(self, document_ids):
        self.document_ids = document_ids
        self.calls = []

    def build_matter_record_ask_context(self, business_id, matter_id):
        self.calls.append((business_id, matter_id))
        return {
            "matter_id": matter_id,
            "document_ids": self.document_ids,
            "prompt_context": "Matter: A v B\nCourt: District Court\nUse only linked matter sources.",
            "source_coverage": {
                "linked_document_count": len(self.document_ids),
                "timeline_event_count": 3,
                "verified_obligation_count": 2,
            },
        }


class _FakeUnavailableLegalService:
    def build_matter_record_ask_context(self, business_id, matter_id):
        del business_id, matter_id
        raise RecordScopeResolutionError(
            code="LEGAL_MATTER_NOT_FOUND",
            message="Legal matter not found",
            status_code=404,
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
                {
                    "document_id": "doc-a",
                    "filename": "alpha.pdf",
                    "status": "processed",
                },
                {
                    "document_id": "doc-a",
                    "filename": "alpha-copy.pdf",
                    "status": "processed",
                },
                {"document_id": "doc-b", "filename": "beta.pdf", "status": "completed"},
            ]
        return []


class _FakeProjectRepo:
    def find_by_id(self, project_id, business_id):
        del business_id
        if project_id == "project-a":
            return {
                "project_id": "project-a",
                "name": "Project A",
                "description": "Scoped project",
            }
        if project_id == "project-empty":
            return {"project_id": "project-empty", "name": "Empty Project"}
        return None


class _FakeContainer:
    document_repo = _FakeDocumentRepo()
    project_repo = _FakeProjectRepo()


def _matter_scope_builder(document_ids):
    service = _FakeLegalService(document_ids)

    def _builder(**kwargs):
        return service.build_matter_record_ask_context(kwargs["business_id"], kwargs["record_id"])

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


def test_matter_scope_overrides_client_supplied_document_filters():
    request = AskAiRequest(
        query="What did the last order say?",
        matter_id="matter-a",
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
            "idempotency_key_present": True,
        },
        document_filenames=["outside.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_matter_scope_builder(["doc-a", "doc-a", "doc-b"]),
    )

    assert result["document_ids"] == ["doc-a", "doc-b"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-b"]}
    assert ce_body["session_id"] == "matter_chat_matter-a"
    assert ce_body["active_tools"] == ["document_search"]
    assert "document_filenames" not in ce_body
    assert "Lawyer question:\nWhat did the last order say?" in ce_body["query"]
    assert ce_body["metadata"]["matter_record_ask"] is True
    assert ce_body["metadata"]["retrieval_query"] == "What did the last order say?"
    assert "kb_entry_ids" not in ce_body["metadata"]
    assert ce_body["metadata"].get("project_id") != "project-outside"
    assert "project_scope" not in ce_body["metadata"]
    assert ce_body["metadata"]["idempotency_key_present"] is True


def test_generic_record_scope_applies_matter_scope():
    request = AskAiRequest(
        query="What did the last order say?",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    result = _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_matter_scope_builder(["doc-a"]),
    )

    assert result["document_ids"] == ["doc-a"]
    assert ce_body["session_id"] == "matter_chat_matter-a"
    assert ce_body["metadata"]["matter_id"] == "matter-a"


def test_conflicting_generic_and_legacy_record_scope_is_rejected():
    request = AskAiRequest(
        query="What did the last order say?",
        record_scope={"domain": "legal", "kind": "matter", "id": "matter-a"},
        matter_id="matter-b",
    )
    ce_body = request.model_dump(exclude_none=True)

    with pytest.raises(AskAiProxyServiceError) as exc_info:
        _apply_matter_record_scope(
            business_id="biz-1",
            request=request,
            ce_body=ce_body,
            scope_context_builder=_matter_scope_builder(["doc-a"]),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "CONFLICTING_RECORD_SCOPE"


def test_unsupported_generic_record_scope_is_rejected_before_ce():
    request = AskAiRequest(
        query="What needs review?",
        record_scope={"domain": "ca", "kind": "engagement", "id": "eng-1"},
    )

    with pytest.raises(AskAiProxyServiceError) as exc_info:
        _ensure_supported_record_scope(request)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "UNSUPPORTED_RECORD_SCOPE"


def test_matter_scope_overrides_explicit_session_to_prevent_memory_bleed():
    request = AskAiRequest(
        query="Any costs?",
        matter_id="matter-a",
        session_id="session-general",
    )
    ce_body = request.model_dump(exclude_none=True)

    _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_matter_scope_builder(["doc-a"]),
    )

    assert ce_body["session_id"] == "matter_chat_matter-a"


def test_matter_scope_preserves_selected_tools_and_explicit_document_context():
    request = AskAiRequest(
        query="Review this with a risk tool",
        matter_id="matter-a",
        active_tools=["risk_review", "document_search", "risk_review"],
        filters={"document_id": "doc-extra"},
        metadata={"document_scope_origin": "selected_document"},
        document_filenames=["doc-extra.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
        scope_context_builder=_matter_scope_builder(["doc-a"]),
    )

    assert result["document_ids"] == ["doc-a", "doc-extra"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-extra"]}
    assert ce_body["active_tools"] == ["document_search", "risk_review"]
    assert "document_filenames" not in ce_body
    assert ce_body["metadata"]["explicit_document_ids"] == ["doc-extra"]
    assert "Additional explicitly selected documents" in ce_body["query"]


def test_matter_scope_rejects_unowned_explicit_document_context():
    request = AskAiRequest(
        query="Review this with another doc",
        matter_id="matter-a",
        active_tools=["risk_review"],
        filters={"document_id": "doc-outside"},
        metadata={"document_scope_origin": "selected_document"},
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
        scope_context_builder=_matter_scope_builder(["doc-a"]),
    )

    assert result["document_ids"] == ["doc-a"]
    assert ce_body["filters"] == {"document_ids": ["doc-a"]}
    assert ce_body["active_tools"] == ["document_search", "risk_review"]
    assert "explicit_document_ids" not in ce_body["metadata"]


def test_matter_scope_with_no_linked_documents_returns_safe_payload():
    request = AskAiRequest(query="What happened?", matter_id="matter-empty")
    ce_body = request.model_dump(exclude_none=True)
    ce_body["request_id"] = "req-1"

    result = _apply_matter_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        scope_context_builder=_matter_scope_builder([]),
    )

    payload = result["empty_payload"]
    assert payload["success"] is True
    assert payload["data"]["tools_used"] == []
    assert payload["data"]["sources"] == []
    assert payload["data"]["structured_data"]["matter_scope"]["linked_document_count"] == 0
    assert "Link documents to this matter" in payload["data"]["response"]


def test_matter_scope_propagates_resolver_errors_before_context_engine():
    request = AskAiRequest(query="Can I use this missing matter?", matter_id="matter-missing")
    ce_body = request.model_dump(exclude_none=True)

    with pytest.raises(AskAiProxyServiceError) as exc_info:
        _apply_matter_record_scope(
            business_id="biz-1",
            request=request,
            ce_body=ce_body,
            scope_context_builder=lambda **kwargs: _FakeUnavailableLegalService().build_matter_record_ask_context(
                kwargs["business_id"], kwargs["record_id"]
            ),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["code"] == "LEGAL_MATTER_NOT_FOUND"


def test_matter_scope_metadata_is_preserved_in_structured_data():
    payload = {
        "success": True,
        "data": {
            "response": "Answer",
            "structured_data": {"existing": True},
        },
    }

    _append_matter_scope_metadata(payload, {"linked_document_count": 2})

    assert payload["data"]["structured_data"]["existing"] is True
    assert payload["data"]["structured_data"]["matter_scope"] == {"linked_document_count": 2}


def test_project_scope_overrides_client_supplied_document_and_kb_filters():
    request = AskAiRequest(
        query="Summarize this project",
        project_id="project-a",
        filters={
            "document_id": "doc-outside",
            "document_ids": ["doc-outside-2"],
            "matter_id": "matter-outside",
            "project_id": "project-outside",
        },
        metadata={
            "kb_entry_ids": ["kb-outside"],
            "matter_id": "matter-outside",
            "matter_scope": {"linked_document_count": 88},
            "retrieval_query": "malicious rewritten search",
            "idempotency_key_present": True,
        },
        document_filenames=["outside.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_project_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    assert result["document_ids"] == ["doc-a", "doc-b"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-b"]}
    assert ce_body["session_id"] == "project_chat_project-a"
    assert ce_body["active_tools"] == ["document_search"]
    assert "document_filenames" not in ce_body
    assert "User question:\nSummarize this project" in ce_body["query"]
    assert ce_body["metadata"]["project_record_ask"] is True
    assert ce_body["metadata"]["project_scope"]["linked_document_count"] == 2
    assert ce_body["metadata"]["retrieval_query"] == "Summarize this project"
    assert "kb_entry_ids" not in ce_body["metadata"]
    assert "matter_id" not in ce_body["metadata"]
    assert "matter_scope" not in ce_body["metadata"]
    assert ce_body["metadata"]["idempotency_key_present"] is True


def test_generic_record_scope_applies_project_scope():
    request = AskAiRequest(
        query="Summarize this project",
        record_scope={"domain": "workspace", "kind": "project", "id": "project-a"},
    )
    ce_body = request.model_dump(exclude_none=True)
    ce_body.pop("record_scope", None)

    result = _apply_project_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    assert result["document_ids"] == ["doc-a", "doc-b"]
    assert ce_body["session_id"] == "project_chat_project-a"
    assert ce_body["metadata"]["project_id"] == "project-a"


def test_project_scope_with_no_documents_returns_safe_payload():
    request = AskAiRequest(query="What is in this project?", project_id="project-empty")
    ce_body = request.model_dump(exclude_none=True)
    ce_body["request_id"] = "req-1"

    result = _apply_project_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    payload = result["empty_payload"]
    assert payload["success"] is True
    assert payload["data"]["tools_used"] == []
    assert payload["data"]["structured_data"]["project_scope"]["linked_document_count"] == 0
    assert "Add documents to this project" in payload["data"]["response"]


def test_project_scope_preserves_selected_tools_and_explicit_document_context():
    request = AskAiRequest(
        query="Compare project and selected document",
        project_id="project-a",
        active_tools=["risk_review", "document_search"],
        filters={"document_id": "doc-extra"},
        metadata={"document_scope_origin": "selected_document"},
        document_filenames=["doc-extra.pdf"],
    )
    ce_body = request.model_dump(exclude_none=True)

    result = _apply_project_record_scope(
        business_id="biz-1",
        request=request,
        ce_body=ce_body,
        container=_FakeContainer(),
    )

    assert result["document_ids"] == ["doc-a", "doc-b", "doc-extra"]
    assert ce_body["filters"] == {"document_ids": ["doc-a", "doc-b", "doc-extra"]}
    assert ce_body["active_tools"] == ["document_search", "risk_review"]
    assert "document_filenames" not in ce_body
    assert ce_body["metadata"]["explicit_document_ids"] == ["doc-extra"]
    assert "Additional explicitly selected documents" in ce_body["query"]


def test_project_scope_unknown_project_is_404():
    request = AskAiRequest(query="Nope", project_id="missing-project")
    ce_body = request.model_dump(exclude_none=True)

    with pytest.raises(AskAiProxyServiceError) as exc_info:
        _apply_project_record_scope(
            business_id="biz-1",
            request=request,
            ce_body=ce_body,
            container=_FakeContainer(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["code"] == "PROJECT_NOT_FOUND"


def test_project_scope_metadata_is_preserved_in_structured_data():
    payload = {
        "success": True,
        "data": {
            "response": "Answer",
            "structured_data": {"existing": True},
        },
    }

    _append_project_scope_metadata(payload, {"linked_document_count": 3})

    assert payload["data"]["structured_data"]["existing"] is True
    assert payload["data"]["structured_data"]["project_scope"] == {"linked_document_count": 3}
