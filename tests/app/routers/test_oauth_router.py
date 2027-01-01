"""Tests for OAuth router."""

import base64
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from redis import RedisError
from tessera_sdk.server.dependencies.auth import get_current_user

from app.core import oauth_state
from app.main import SKIP_AUTH_PATHS
from app.routers import oauth_router


class _FakeStateCache:
    """In-memory stand-in for the SDK cache and its Redis client."""

    namespace = oauth_state.OAUTH_STATE_NAMESPACE

    def __init__(self):
        self.values = {}
        self.ttls = []
        self.fail = False
        self.redis_client = self

    def write(self, key, value, ttl=None):
        # The SDK reports a lost connection by returning False.
        if self.fail:
            return False
        self.values[f"{self.namespace}:{key}"] = json.dumps(value)
        self.ttls.append(ttl)
        return True

    def getdel(self, key):
        if self.fail:
            raise RedisError("down")
        return self.values.pop(key, None)


@pytest.fixture(autouse=True)
def state_cache(monkeypatch):
    cache = _FakeStateCache()
    monkeypatch.setattr(oauth_state, "_state_cache", lambda: cache)
    return cache


@pytest.fixture
def slack(monkeypatch):
    """Configure Slack and record token exchanges and installations."""
    calls = SimpleNamespace(exchanged=[], installed=[])
    monkeypatch.setattr(
        oauth_router,
        "get_settings",
        lambda: SimpleNamespace(
            slack_client_id="client-123",
            slack_client_secret="secret",
            slack_oauth_success_url="https://ui.example.com/done",
        ),
    )

    class FakeWebClient:
        def oauth_v2_access(self, **kwargs):
            calls.exchanged.append(kwargs["code"])
            return {"ok": True, "team": {"id": "T1"}, "access_token": "xoxb"}

    class FakeInstallCommand:
        def __init__(self, db):
            pass

        def execute(self, **kwargs):
            calls.installed.append(kwargs["tessera_user_id"])

    monkeypatch.setattr(oauth_router, "WebClient", FakeWebClient)
    monkeypatch.setattr(oauth_router, "InstallChannelCommand", FakeInstallCommand)
    return calls


def _start(client):
    """Start an install and return the state from the link."""
    response = client.post("/oauth/slack/install")
    assert response.status_code == 200
    return parse_qs(urlparse(response.json()["authorize_url"]).query)["state"][0]


def _finish(client, state):
    return client.get(
        "/oauth/slack/callback",
        params={"code": "abc", "state": state},
        follow_redirects=False,
    )


def test_slack_install_returns_authorize_url_json(client, monkeypatch):
    """POST /oauth/slack/install returns Slack authorize URL payload."""
    monkeypatch.setattr(
        oauth_router,
        "get_settings",
        lambda: SimpleNamespace(slack_client_id="client-123"),
    )

    response = client.post("/oauth/slack/install")

    assert response.status_code == 200
    data = response.json()
    assert "authorize_url" in data

    parsed = urlparse(data["authorize_url"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "slack.com"
    assert parsed.path == "/oauth/v2/authorize"

    query = parse_qs(parsed.query)
    assert query["client_id"] == ["client-123"]
    assert query["scope"] == [oauth_router._SLACK_BOT_SCOPES]
    assert query["state"]


def test_slack_install_get_method_not_allowed(client):
    """GET /oauth/slack/install is no longer allowed."""
    response = client.get("/oauth/slack/install")
    assert response.status_code == 405


def test_slack_install_returns_503_when_not_configured(client, monkeypatch):
    """POST /oauth/slack/install fails when Slack client id is missing."""
    monkeypatch.setattr(
        oauth_router,
        "get_settings",
        lambda: SimpleNamespace(slack_client_id=None),
    )

    response = client.post("/oauth/slack/install")

    assert response.status_code == 503
    assert response.json()["detail"] == "Slack integration not configured"


def test_slack_install_completes_for_the_user_who_started_it(
    client, slack, state_cache, setup_user
):
    state = _start(client)
    assert str(setup_user.id) not in state
    assert state_cache.ttls == [600]

    response = _finish(client, state)

    assert response.status_code == 307
    assert response.headers["location"] == "https://ui.example.com/done"
    assert slack.installed == [str(setup_user.id)]


def test_slack_callback_rejects_a_state_built_from_a_user_id(client, slack, setup_user):
    forged = base64.urlsafe_b64encode(str(setup_user.id).encode()).decode()

    assert _finish(client, forged).status_code == 400
    assert slack.exchanged == [] and slack.installed == []


def test_slack_callback_rejects_another_user(client, client_another_user, slack):
    state = _start(client)

    assert _finish(client_another_user, state).status_code == 400
    assert slack.exchanged == [] and slack.installed == []

    # The rejected attempt did not use up the pending install.
    assert _finish(client, state).status_code == 307


def test_slack_callback_requires_a_signed_in_user(client, slack):
    state = _start(client)
    client.app.dependency_overrides.pop(get_current_user)
    client.app.state.test_user = None

    assert _finish(client, state).status_code == 401
    assert "/oauth/slack/callback" not in SKIP_AUTH_PATHS
    assert slack.exchanged == [] and slack.installed == []


def test_slack_state_works_only_once(client, slack):
    state = _start(client)

    assert _finish(client, state).status_code == 307
    assert _finish(client, state).status_code == 400
    assert len(slack.installed) == 1


def test_slack_install_fails_closed_without_the_state_store(client, slack, state_cache):
    state = _start(client)
    state_cache.fail = True

    assert client.post("/oauth/slack/install").status_code == 503
    assert _finish(client, state).status_code == 503
    assert slack.exchanged == [] and slack.installed == []
