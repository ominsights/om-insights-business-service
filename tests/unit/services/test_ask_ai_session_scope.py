from types import SimpleNamespace

import pytest

from models.ask_ai.schemas import SelectedContextMutation
from services.ask_ai.record_context import RECORD_CONTEXT_VERSION, build_record_context_payload
from services.ask_ai.session_scope import (
    apply_selected_context_mutation,
    build_ce_scope_payload,
    default_session_scope,
    normalize_session_scope,
)
from services.ask_ai.types import AskAiProxyServiceError
from services.verticals.dispatch.record_scope import RecordScopeResolutionError


class _DocumentRepo:
    def __init__(self, docs, project_docs=None):
        self.docs = docs
        self.project_docs = project_docs or {}

    def find_by_ids(self, business_id, document_ids):
        del business_id
        return [
            {"document_id": document_id, "filename": self.docs[document_id]}
            for document_id in document_ids
            if document_id in self.docs
        ]

    def find_by_project(self, project_id, business_id):
        del business_id
        return self.project_docs.get(project_id, [])


class _ProjectRepo:
    def __init__(self, projects):
        self.projects = projects

    def find_by_id(self, project_id, business_id):
        del business_id
        return self.projects.get(project_id)


class _KnowledgeBaseRepo:
    def __init__(self, entries):
        self.entries = entries

    def find_active_by_ids(self, *, business_id, entry_ids):
        del business_id
        return [
            {"entry_id": entry_id, "title": self.entries[entry_id]}
            for entry_id in entry_ids
            if entry_id in self.entries
        ]


def _container(*, docs=None, entries=None, projects=None, project_docs=None):
    return SimpleNamespace(
        document_repo=_DocumentRepo(docs or {}, project_docs=project_docs),
        knowledge_base_repo=_KnowledgeBaseRepo(entries or {}),
        project_repo=_ProjectRepo(projects or {}),
    )


def test_document_replace_is_idempotent_when_scope_is_already_selected_document():
    scope = {
        **default_session_scope(revision=7),
        "mode": "documents",
        "documents": {"ids": ["doc-1"], "labels": ["Agreement.pdf"]},
    }

    next_scope = apply_selected_context_mutation(
        current_scope=scope,
        mutation=SelectedContextMutation(
            action="replace",
            mode="documents",
            documents={"ids": ["doc-1"]},
            knowledge={"entry_ids": []},
        ),
        dependencies=_container(docs={"doc-1": "Agreement.pdf"}),
        business_id="biz",
        user_id="user",
    )

    assert next_scope["mode"] == "documents"
    assert next_scope["documents"] == {"ids": ["doc-1"], "labels": ["Agreement.pdf"]}
    assert next_scope["revision"] == 7


def test_selected_document_replace_clears_previous_record_scope():
    scope = {
        **default_session_scope(revision=2),
        "mode": "record",
        "record": {"domain": "legal", "kind": "matter", "id": "matter-1", "label": "Matter 1"},
        "knowledge": {"entry_ids": ["kb-1"], "labels": ["Style"]},
    }

    next_scope = apply_selected_context_mutation(
        current_scope=scope,
        mutation=SelectedContextMutation(
            action="replace",
            mode="documents",
            documents={"ids": ["doc-2"]},
            knowledge={"entry_ids": []},
        ),
        dependencies=_container(docs={"doc-2": "Notice.pdf"}, entries={"kb-1": "Style"}),
        business_id="biz",
        user_id="user",
    )

    assert next_scope["mode"] == "documents"
    assert next_scope["record"] is None
    assert next_scope["documents"] == {"ids": ["doc-2"], "labels": ["Notice.pdf"]}
    assert next_scope["knowledge"] == {"entry_ids": [], "labels": []}
    assert next_scope["revision"] == 3


def test_normalize_documents_mode_without_ids_returns_general_and_clears_stale_record():
    scope = normalize_session_scope(
        {
            "mode": "documents",
            "documents": {"ids": [], "labels": ["stale.pdf"]},
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1", "label": "Matter 1"},
            "revision": 4,
        }
    )

    assert scope["mode"] == "general"
    assert scope["documents"] == {"ids": [], "labels": []}
    assert scope["record"] is None
    assert scope["revision"] == 4


def test_same_record_replace_does_not_increment_revision_when_only_labels_changed():
    scope = {
        **default_session_scope(revision=5),
        "mode": "record",
        "record": {"domain": "legal", "kind": "matter", "id": "matter-1", "label": "Matter One"},
        "documents": {"ids": [], "labels": ["Old filename.pdf"]},
        "knowledge": {"entry_ids": ["kb-1"], "labels": ["Old KB label"]},
    }

    next_scope = apply_selected_context_mutation(
        current_scope=scope,
        mutation=SelectedContextMutation(
            action="replace",
            mode="record",
            record={"domain": "legal", "kind": "matter", "id": "matter-1"},
            knowledge={"entry_ids": ["kb-1"]},
        ),
        dependencies=_container(entries={"kb-1": "New KB label"}),
        business_id="biz",
        user_id="user",
    )

    assert next_scope["mode"] == "record"
    assert next_scope["record"] == {"domain": "legal", "kind": "matter", "id": "matter-1", "label": None}
    assert next_scope["knowledge"] == {"entry_ids": ["kb-1"], "labels": ["New KB label"]}
    assert next_scope["revision"] == 5


def test_selected_knowledge_replace_removes_unselected_entries_without_changing_mode():
    scope = {
        **default_session_scope(revision=4),
        "mode": "workspace",
        "knowledge": {"entry_ids": ["kb-1", "kb-2"], "labels": ["Style", "Template"]},
    }

    next_scope = apply_selected_context_mutation(
        current_scope=scope,
        mutation=SelectedContextMutation(action="replace", knowledge={"entry_ids": ["kb-2"]}),
        dependencies=_container(entries={"kb-1": "Style", "kb-2": "Template"}),
        business_id="biz",
        user_id="user",
    )

    assert next_scope["mode"] == "workspace"
    assert next_scope["knowledge"] == {"entry_ids": ["kb-2"], "labels": ["Template"]}
    assert next_scope["revision"] == 5


def test_general_replace_with_knowledge_clears_primary_scope_but_keeps_selected_kb():
    scope = {
        **default_session_scope(revision=6),
        "mode": "record",
        "record": {"domain": "legal", "kind": "matter", "id": "matter-1", "label": "Matter 1"},
        "documents": {"ids": ["doc-1"], "labels": ["Agreement.pdf"]},
    }

    next_scope = apply_selected_context_mutation(
        current_scope=scope,
        mutation=SelectedContextMutation(action="replace", mode="general", knowledge={"entry_ids": ["kb-1"]}),
        dependencies=_container(entries={"kb-1": "Style guide"}),
        business_id="biz",
        user_id="user",
    )

    assert next_scope["mode"] == "general"
    assert next_scope["record"] is None
    assert next_scope["documents"] == {"ids": [], "labels": []}
    assert next_scope["knowledge"] == {"entry_ids": ["kb-1"], "labels": ["Style guide"]}
    assert next_scope["revision"] == 7


def test_invalid_selected_document_is_rejected_before_ce_payload_build():
    with pytest.raises(AskAiProxyServiceError) as exc:
        apply_selected_context_mutation(
            current_scope=default_session_scope(),
            mutation=SelectedContextMutation(
                action="replace",
                mode="documents",
                documents={"ids": ["missing-doc"]},
            ),
            dependencies=_container(docs={}),
            business_id="biz",
            user_id="user",
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "INVALID_DOCUMENT_SCOPE"


def test_invalid_selected_knowledge_entry_is_rejected_before_ce_payload_build():
    with pytest.raises(AskAiProxyServiceError) as exc:
        apply_selected_context_mutation(
            current_scope=default_session_scope(),
            mutation=SelectedContextMutation(action="replace", knowledge={"entry_ids": ["missing-kb"]}),
            dependencies=_container(entries={}),
            business_id="biz",
            user_id="user",
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "INVALID_KB_SCOPE"


def test_workspace_scope_payload_sets_ce_workspace_intent_from_stored_scope():
    resolved = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=3),
            "mode": "workspace",
            "knowledge": {"entry_ids": ["kb-1"], "labels": ["Policy"]},
        },
        query="Find anything relevant",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=None,
    )

    assert resolved.filters == {}
    assert resolved.metadata["scope_mode"] == "workspace_search"
    assert resolved.metadata["workspace_search_intent"] is True
    assert resolved.metadata["kb_entry_ids"] == ["kb-1"]
    assert resolved.active_context["mode"] == "workspace"


def test_record_scope_payload_uses_stored_session_scope_not_session_id_conventions():
    def builder(*, scope_type, business_id, record_id):
        assert scope_type == "matter"
        assert business_id == "biz"
        assert record_id == "matter-1"
        return {
            "document_ids": ["doc-a", "doc-a", "doc-b"],
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": "Matter details from Business Service.",
                    "count": 1,
                }
            ],
            "source_coverage": {"linked_document_count": 2},
            "record": {"label": "Matter 1"},
        }

    resolved = build_ce_scope_payload(
        dependencies=_container(docs={"doc-extra": "Extra.pdf"}),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=9),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
            "documents": {"ids": ["doc-extra"], "labels": ["Extra.pdf"]},
        },
        query="What changed?",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert resolved.scope_mode == "record"
    assert resolved.filters == {"document_ids": ["doc-a", "doc-b", "doc-extra"]}
    assert resolved.metadata["effective_session_id"] == "session_opaque"
    assert resolved.metadata["record_scope"] == {"domain": "legal", "kind": "matter", "id": "matter-1"}
    assert resolved.active_context["record"]["label"] == "Matter 1"
    assert resolved.active_context["record"]["linked_document_count"] == 2
    assert resolved.active_context["record"]["record_context_version"] == RECORD_CONTEXT_VERSION
    assert resolved.active_context["record"]["record_context_hash"]
    assert resolved.active_context["record"]["record_context_revision"] == 9
    assert resolved.active_context["record"]["record_document_ids"] == ["doc-a", "doc-b"]
    assert resolved.active_context["documents"] == {"ids": ["doc-extra"], "labels": ["Extra.pdf"]}
    assert resolved.record_context["label"] == "Matter 1"


def test_record_scope_followup_reuses_stored_context_hash_without_rebuilding_full_packet():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        if calls["count"] > 1:
            raise AssertionError("record context should not rebuild for an ordinary follow-up")
        return {
            "document_ids": ["doc-a"],
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": "Matter details from Business Service.",
                    "count": 1,
                }
            ],
            "source_coverage": {"linked_document_count": 1},
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=4),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    followup = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="Explain that in simpler terms",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 1
    assert followup.record_context is None
    assert followup.filters == {"document_ids": ["doc-a"]}
    assert followup.metadata["record_context_hash"] == first.active_context["record"]["record_context_hash"]
    assert followup.metadata["record_context_source"] == "stored_session_scope"
    assert followup.record_scope_metadata["hydrated_from_record_context_memory"] is True


def test_record_scope_freshness_query_rebuilds_even_when_hash_is_stored():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "document_ids": ["doc-a"],
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter details build {calls['count']}.",
                    "count": 1,
                }
            ],
            "source_coverage": {"linked_document_count": 1},
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=4),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="What is the latest next date?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"


def test_record_scope_status_question_rebuilds_instead_of_reusing_stored_hash():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter status build {calls['count']}.",
                    "count": 1,
                }
            ],
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="What is the case status?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"


def test_record_scope_indian_date_language_rebuilds_instead_of_reusing_stored_hash():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter date build {calls['count']}.",
                    "count": 1,
                }
            ],
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="kal ki tarikh kya hai?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"


def test_record_summary_is_a_supported_record_context_source_type():
    payload = build_record_context_payload(
        selector={"domain": "legal", "kind": "matter", "id": "matter-1"},
        scope_context={
            "record": {"label": "Matter 1"},
            "source_blocks": [
                {
                    "source_type": "record_summary",
                    "label": "Latest intelligence brief",
                    "content": "AI-generated summary orientation.",
                    "count": 1,
                }
            ],
        },
    )

    assert payload["source_blocks"][0]["source_type"] == "record_summary"
    assert payload["coverage"]["source_types"] == ["record_summary"]


def test_project_record_scope_uses_generic_session_scope_contract():
    resolved = build_ce_scope_payload(
        dependencies=_container(
            projects={"project-a": {"project_id": "project-a", "name": "Project A", "description": "Scoped project"}},
            project_docs={
                "project-a": [
                    {"document_id": "doc-a", "filename": "alpha.pdf", "status": "processed"},
                    {"document_id": "doc-a", "filename": "alpha-copy.pdf", "status": "processed"},
                    {"document_id": "doc-b", "filename": "beta.pdf", "status": "completed"},
                    {"document_id": "doc-c", "filename": "draft.pdf", "status": "processing"},
                ]
            },
        ),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "workspace", "kind": "project", "id": "project-a"},
        },
        query="Summarize this project",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=None,
    )

    assert resolved.scope_mode == "record"
    assert resolved.filters == {"document_ids": ["doc-a", "doc-b"]}
    assert resolved.metadata["record_scope"] == {"domain": "workspace", "kind": "project", "id": "project-a"}
    assert resolved.metadata["record_scope_context"]["label"] == "Project A"
    assert resolved.active_context["record"]["label"] == "Project A"
    assert resolved.record_context["source_blocks"][0]["source_type"] == "record_details"


def test_record_scope_with_no_usable_context_returns_safe_payload():
    def builder(**kwargs):
        del kwargs
        return {"document_ids": [], "source_blocks": [], "source_coverage": {}, "record": {"label": "Empty"}}

    resolved = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-empty"},
        },
        query="What happened?",
        request_id="req-empty",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert resolved.scope_mode == "empty_record"
    assert resolved.filters == {"document_ids": []}
    assert resolved.record_context is None
    assert resolved.empty_payload["success"] is True
    assert resolved.empty_payload["data"]["tools_used"] == []
    assert resolved.empty_payload["data"]["structured_data"]["record_scope"]["linked_document_count"] == 0
    assert resolved.empty_payload["data"]["context_strategy"]["actual"]["answer_basis"] == "no_record_context"


def test_unsupported_generic_record_scope_is_rejected_before_ce_call():
    def builder(**kwargs):
        del kwargs
        raise RecordScopeResolutionError(
            code="UNSUPPORTED_RECORD_SCOPE",
            message="This record scope is not supported for Ask AI.",
            status_code=400,
            status="unsupported_scope",
        )

    with pytest.raises(AskAiProxyServiceError) as exc:
        build_ce_scope_payload(
            dependencies=_container(),
            business_id="biz",
            session_scope={
                **default_session_scope(),
                "mode": "record",
                "record": {"domain": "ca", "kind": "engagement", "id": "eng-1"},
            },
            query="What needs review?",
            request_id="req-unsupported",
            session_id="session_opaque",
            scope_context_builder=builder,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "UNSUPPORTED_RECORD_SCOPE"
