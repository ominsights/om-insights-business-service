from services.documents.scope_validation_service import DocumentScopeValidationService


class _DocumentRepo:
    def find_by_ids(self, business_id, document_ids):
        assert business_id == "biz-a"
        return [{"document_id": "A-DOC-001", "business_id": "biz-a"}]

    def find_by_project(self, project_id, business_id):
        assert project_id == "proj-a"
        assert business_id == "biz-a"
        return [{"document_id": "A-DOC-001"}, {"document_id": "A-DOC-002"}]


class _ProjectRepo:
    def find_by_id(self, project_id, business_id):
        return {"project_id": project_id, "business_id": business_id} if project_id == "proj-a" else None


def test_document_scope_validation_returns_only_business_owned_scope():
    service = DocumentScopeValidationService(document_repo=_DocumentRepo(), project_repo=_ProjectRepo())

    result = service.validate_scope(
        business_id="biz-a",
        document_ids=["A-DOC-001", "B-DOC-001", "A-DOC-001"],
        project_id="proj-a",
    )

    assert result["status"] == "partially_valid"
    assert result["document_ids"]["requested"] == ["A-DOC-001", "B-DOC-001"]
    assert result["document_ids"]["owned"] == ["A-DOC-001"]
    assert result["document_ids"]["rejected"] == [
        {"document_id": "B-DOC-001", "reason": "not_owned_or_missing"}
    ]
    assert result["project"]["owned"] is True
    assert result["project"]["document_ids"] == ["A-DOC-001", "A-DOC-002"]
