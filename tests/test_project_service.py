from services.documents.project_service import ProjectService


class FakeProjectRepository:
    def __init__(self):
        self.deleted = []

    def find_by_id(self, project_id, business_id):
        return {"project_id": project_id, "business_id": business_id, "is_default": False}

    def delete(self, project_id, business_id):
        self.deleted.append((project_id, business_id))
        return True


class FakeDocumentRepository:
    def __init__(self):
        self.fallback_deleted = []

    def find_by_project(self, project_id, business_id):
        return [
            {"document_id": "doc_1", "business_id": business_id, "project_id": project_id},
            {"_id": "doc_2", "business_id": business_id, "project_id": project_id},
        ]

    def delete_by_project(self, project_id, business_id):
        self.fallback_deleted.append((project_id, business_id))
        return 2


class FakeDocumentService:
    def __init__(self):
        self.deleted = []

    def delete_document(self, document_id, business_id):
        self.deleted.append((document_id, business_id))
        return True


def test_project_delete_uses_canonical_document_cleanup_when_available():
    project_repo = FakeProjectRepository()
    document_repo = FakeDocumentRepository()
    document_service = FakeDocumentService()
    service = ProjectService(
        project_repo=project_repo,
        document_repo=document_repo,
        document_service=document_service,
    )

    assert service.delete_project("proj_1", "biz_1") is True
    assert document_service.deleted == [("doc_1", "biz_1"), ("doc_2", "biz_1")]
    assert document_repo.fallback_deleted == []
    assert project_repo.deleted == [("proj_1", "biz_1")]


def test_project_delete_keeps_legacy_repository_fallback():
    project_repo = FakeProjectRepository()
    document_repo = FakeDocumentRepository()
    service = ProjectService(project_repo=project_repo, document_repo=document_repo)

    assert service.delete_project("proj_1", "biz_1") is True
    assert document_repo.fallback_deleted == [("proj_1", "biz_1")]
    assert project_repo.deleted == [("proj_1", "biz_1")]
