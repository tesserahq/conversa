"""Tests for replacing a session that was reset or has expired."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from app.channels.envelope import InboundMessage
from app.models.session import Session
from app.repositories import session_manager
from app.repositories.session_manager import SessionManager


def _session(user, **values):
    return Session(
        session_key="telegram:reset",
        user_id=user.id,
        channel="telegram",
        chat_id="reset",
        **values,
    )


def test_reset_replaces_the_session_and_can_be_repeated(client, db, setup_user):
    original = _session(setup_user)
    db.add(original)
    db.commit()

    ids = [str(original.id)]
    for _ in range(2):
        response = client.post(f"/sessions/{ids[-1]}/reset")
        assert response.status_code == 200, response.json()
        assert response.json()["session_key"] == "telegram:reset"
        ids.append(response.json()["id"])

    assert len(set(ids)) == 3
    assert client.get(f"/sessions/{ids[0]}").status_code == 404


def test_expired_session_is_replaced_on_the_next_message(db, setup_user, monkeypatch):
    monkeypatch.setattr(
        session_manager,
        "get_settings",
        lambda: SimpleNamespace(
            session_expiry_mode="idle", session_expiry_idle_minutes=30
        ),
    )
    msg = InboundMessage(
        channel="telegram",
        account_id="bot",
        chat_id="reset",
        sender_id="sender",
        text="hello",
        thread_id=None,
        message_id="1",
        timestamp=datetime.now(timezone.utc),
        raw={},
    )
    manager = SessionManager(db)
    first = manager.get_or_create_session(msg, setup_user.id)
    first.last_message_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.flush()

    second = manager.get_or_create_session(msg, setup_user.id)

    assert second.id != first.id
    assert manager.get_or_create_session(msg, setup_user.id).id == second.id


def test_active_sessions_still_need_a_unique_key(db, setup_user):
    db.add(_session(setup_user))
    db.flush()
    db.add(_session(setup_user))

    with pytest.raises(IntegrityError):
        db.flush()
