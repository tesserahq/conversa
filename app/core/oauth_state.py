"""Single-use OAuth state for channel installations."""

from __future__ import annotations

import json
import secrets
from typing import Optional

from redis import RedisError
from tessera_sdk.infra.cache import Cache

from app.infra.logging_config import get_logger

logger = get_logger("oauth_state")

OAUTH_STATE_NAMESPACE = "oauth_state"
OAUTH_STATE_TTL_SECONDS = 600


class OAuthStateUnavailable(Exception):
    """The state store could not be reached."""


def _state_cache() -> Cache:
    return Cache(namespace=OAUTH_STATE_NAMESPACE)


def issue_state(channel: str, user_id: str) -> str:
    """Create an unguessable state that maps to the user starting the install."""
    state = secrets.token_urlsafe(32)
    try:
        stored = _state_cache().write(
            f"{channel}:{state}", user_id, ttl=OAUTH_STATE_TTL_SECONDS
        )
    except RedisError as exc:
        raise OAuthStateUnavailable from exc
    if not stored:
        raise OAuthStateUnavailable
    return state


def consume_state(
    channel: str, state: str, browser_state: Optional[str]
) -> Optional[str]:
    """Return the user who started the install, or None if the state is invalid.

    The browser must present the same state in its cookie. That is checked first,
    so a request from another browser cannot use up a pending state. Reading and
    deleting is one Redis operation, so a state works only once.
    """
    if not browser_state or not secrets.compare_digest(
        state.encode(), browser_state.encode()
    ):
        return None
    cache = _state_cache()
    try:
        value = cache.redis_client.getdel(f"{cache.namespace}:{channel}:{state}")
    except RedisError as exc:
        raise OAuthStateUnavailable from exc
    return json.loads(value) if value is not None else None
