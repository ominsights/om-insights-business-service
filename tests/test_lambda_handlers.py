import json


def test_http_handler_does_not_create_mangum_at_import():
    import lambda_handlers.http as http_handler

    assert http_handler._asgi_handler is None


def test_chat_cleanup_handler_bounds_inputs_and_ignores_business_id(monkeypatch):
    class FakeChatSessionService:
        def __init__(self):
            self.calls = []

        def cleanup_empty_sessions(self, *, max_delete, older_than_hours, business_id=None):
            self.calls.append((max_delete, older_than_hours, business_id))
            return {
                "deleted_count": 0,
                "max_delete": max_delete,
                "older_than_hours": older_than_hours,
            }

    class FakeContainer:
        def __init__(self):
            self.chat_session_service = FakeChatSessionService()

    fake_container = FakeContainer()

    import container
    from lambda_handlers import chat_cleanup

    monkeypatch.setattr(container, "get_container", lambda: fake_container)

    result = chat_cleanup.handler(
        {
            "detail": {
                "max_delete": 9999,
                "older_than_hours": "bad",
                "business_id": "ignored-business",
            }
        },
        None,
    )

    assert result["max_delete"] == 1000
    assert result["older_than_hours"] == 24
    assert fake_container.chat_session_service.calls == [(1000, 24, None)]


def test_legal_order_pdf_worker_processes_valid_sqs_message(monkeypatch):
    class FakeOrderPdfService:
        def __init__(self):
            self.messages = []

        def process_order_pdf_download_message(self, body):
            self.messages.append(body)

    class FakeLegalContainer:
        def __init__(self):
            self.order_pdf_service = FakeOrderPdfService()

    fake_container = FakeLegalContainer()

    from lambda_handlers import legal_order_pdf_worker
    from services.verticals.legal import container as legal_container

    monkeypatch.setattr(legal_container, "get_legal_container", lambda: fake_container)
    body = {"action": "download_legal_order_pdf", "order_id": "order_1"}

    result = legal_order_pdf_worker.handler(
        {"Records": [{"messageId": "msg_1", "body": json.dumps(body)}]},
        None,
    )

    assert result == {"batchItemFailures": []}
    assert fake_container.order_pdf_service.messages == [body]


def test_legal_order_pdf_worker_rejects_malformed_message_without_crashing():
    from lambda_handlers import legal_order_pdf_worker

    result = legal_order_pdf_worker.handler(
        {"Records": [{"messageId": "msg_bad", "body": "{"}]},
        None,
    )

    assert result == {"batchItemFailures": [{"itemIdentifier": "msg_bad"}]}


def test_legal_obligation_review_worker_processes_valid_sqs_message(monkeypatch):
    class FakeMatterService:
        def __init__(self):
            self.messages = []

        def process_legal_obligation_review_message(self, body):
            self.messages.append(body)

    class FakeLegalContainer:
        def __init__(self):
            self.service = FakeMatterService()

    fake_container = FakeLegalContainer()

    from lambda_handlers import legal_obligation_review_worker
    from services.verticals.legal import container as legal_container

    monkeypatch.setattr(legal_container, "get_legal_container", lambda: fake_container)
    body = {
        "action": "generate_legal_obligation_review",
        "business_id": "business-1",
        "matter_id": "matter-1",
        "run_id": "run-1",
    }

    result = legal_obligation_review_worker.handler(
        {"Records": [{"messageId": "msg_1", "body": json.dumps(body)}]},
        None,
    )

    assert result == {"batchItemFailures": []}
    assert fake_container.service.messages == [body]


def test_legal_obligation_review_worker_rejects_unsupported_message():
    from lambda_handlers import legal_obligation_review_worker

    result = legal_obligation_review_worker.handler(
        {"Records": [{"messageId": "msg_bad", "body": json.dumps({"action": "wrong"})}]},
        None,
    )

    assert result == {"batchItemFailures": [{"itemIdentifier": "msg_bad"}]}
