from services.chat_session_service import ChatSessionService


class FakeSessionRepo:
    pass


class FakeDocumentRepo:
    def __init__(self, documents):
        self.documents = documents
        self.calls = []

    def find_by_id(self, document_id, business_id):
        self.calls.append((document_id, business_id))
        return self.documents.get((document_id, business_id))


def test_empty_document_session_requires_tenant_owned_document():
    document_repo = FakeDocumentRepo({
        ("doc-123", "business-1"): {"document_id": "doc-123", "business_id": "business-1"}
    })
    service = ChatSessionService(repo=FakeSessionRepo(), document_repo=document_repo)

    session = service.empty_document_session("doc_chat_doc-123", "business-1")

    assert session is not None
    assert session["id"] == "doc_chat_doc-123"
    assert session["document_id"] == "doc-123"
    assert document_repo.calls == [("doc-123", "business-1")]


def test_empty_document_session_rejects_missing_or_cross_tenant_document():
    document_repo = FakeDocumentRepo({
        ("doc-123", "business-1"): {"document_id": "doc-123", "business_id": "business-1"}
    })
    service = ChatSessionService(repo=FakeSessionRepo(), document_repo=document_repo)

    assert service.empty_document_session("doc_chat_doc-123", "business-2") is None
    assert service.empty_document_session("session_regular", "business-1") is None
