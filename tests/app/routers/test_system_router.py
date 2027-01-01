from types import SimpleNamespace

from app.routers import system


def test_redis_group_uses_sdk_connection_settings(monkeypatch):
    monkeypatch.setattr(
        system,
        "get_sdk_settings",
        lambda: SimpleNamespace(
            redis_connection_url="redis://conversa:test-password@redis-primary:6380/0",
            redis_host="ignored-host",
            redis_port=6379,
            redis_namespace="conversa",
        ),
    )

    group = system._get_redis_group()

    assert group.host == "redis-primary"
    assert group.port == 6380
    assert group.namespace == "conversa"


def test_get_system_settings_returns_grouped_settings(client):
    response = client.get("/system/settings")

    assert response.status_code == 200, response.json()
    data = response.json()
    assert set(data) == {
        "app",
        "database",
        "general",
        "telemetry",
        "redis",
        "services",
    }
    assert data["telemetry"]["otel_service_name"] == "conversa"
