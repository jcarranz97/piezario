from fastapi.testclient import TestClient

from app.config import settings


def test_health_reports_database(client: TestClient):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_version(client: TestClient):
    body = client.get("/api/v1/version").json()
    assert body["version"] == settings.VERSION
    assert body["git_sha"] == settings.GIT_SHA


def test_unknown_route_uses_error_envelope(client: TestClient):
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_ERROR"
