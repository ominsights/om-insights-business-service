from fastapi.testclient import TestClient

from app import app


def test_health_is_shallow_liveness_check():
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "business-service",
        "version": "2.2.0",
    }


def test_readiness_checks_mongodb(monkeypatch):
    class FakeAdmin:
        def command(self, value):
            assert value == "ping"

    class FakeClient:
        admin = FakeAdmin()

    class FakeMongo:
        client = FakeClient()

    class FakeContainer:
        mongodb = FakeMongo()

    import container

    monkeypatch.setattr(container, "get_container", lambda: FakeContainer())

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 200
    assert response.json()["checks"] == {"mongodb": "healthy"}


def test_readiness_returns_503_without_dependency_details(monkeypatch):
    class FakeAdmin:
        def command(self, value):
            raise RuntimeError("mongodb://user:password@example.test")

    class FakeClient:
        admin = FakeAdmin()

    class FakeMongo:
        client = FakeClient()

    class FakeContainer:
        mongodb = FakeMongo()

    import container

    monkeypatch.setattr(container, "get_container", lambda: FakeContainer())

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"
    assert response.json()["checks"] == {"mongodb": "unhealthy"}
    assert response.json()["error"] == "Dependency health check failed"
