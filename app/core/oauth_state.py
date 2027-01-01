"""Single-use OAuth state for channel installations."""

from __future__ import annotations

import secrets

from redis import RedisError
from tessera_sdk.infra.cache import Cache

OAUTH_STATE_NAMESPACE = "oauth_state"
OAUTH_STATE_TTL_SECONDS = 600


class OAuthStateUnavailable(Exception):
    """The state store could not be reached."""


def _state_cache() -> Cache:
    return Cache(namespace=OAUTH_STATE_NAMESPACE)


def _state_key(channel: str, user_id: str, state: str) -> str:
    return f"{channel}:{user_id}:{state}"


def issue_state(channel: str, user_id: str) -> str:
    """Create an unguessable state that only this user can complete."""
    state = secrets.token_urlsafe(32)
    try:
        stored = _state_cache().write(
            _state_key(channel, user_id, state), True, ttl=OAUTH_STATE_TTL_SECONDS
        )
    except RedisError as exc:
        raise OAuthStateUnavailable from exc
    if not stored:
        raise OAuthStateUnavailable
    return state


def consume_state(channel: str, user_id: str, state: str) -> bool:
    """Return whether this user started the install, and use up the state.

    The key includes the user, so another user's attempt cannot use up a pending
    state. Reading and deleting is one Redis operation, so a state works only once.
    """
    cache = _state_cache()
    key = f"{cache.namespace}:{_state_key(channel, user_id, state)}"
    try:
        return cache.redis_client.getdel(key) is not None
    except RedisError as exc:
        raise OAuthStateUnavailable from exc
