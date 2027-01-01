"""Tests for the chat history SessionManager sends to the LLM."""

from datetime import datetime, timedelta

import pytest

from app.models.session import Session
from app.models.session_message import SessionMessage
from app.repositories.session_manager import SessionManager

START = datetime(2026, 1, 1)


@pytest.fixture
def chat_session(db, setup_user):
    session = Session(
        session_key="telegram:history",
        user_id=setup_user.id,
        channel="telegram",
        chat_id="history",
    )
    db.add(session)
    db.flush()
    return session


def _add_messages(db, session, first, last):
    """Add messages numbered first..last, one minute apart."""
    db.add_all(
        SessionMessage(
            session_id=session.id,
            direction="inbound" if n % 2 else "outbound",
            content=f"message {n}",
            created_at=START + timedelta(minutes=n),
        )
        for n in range(first, last + 1)
    )
    db.flush()


def test_history_returns_the_newest_messages_in_order(db, chat_session):
    _add_messages(db, chat_session, 1, 60)

    history = SessionManager(db).get_history_for_llm(chat_session.id, limit=50)

    assert [m["content"] for m in history] == [f"message {n}" for n in range(11, 61)]
    assert history[0]["role"] == "user"
    assert history[-1]["role"] == "assistant"


def test_history_keeps_the_latest_summary_after_many_new_messages(db, chat_session):
    for minute, content in ((0, "old summary"), (1, "latest summary")):
        db.add(
            SessionMessage(
                session_id=chat_session.id,
                direction="outbound",
                content=content,
                extra={"compact_summary": True},
                created_at=START + timedelta(minutes=minute),
            )
        )
    _add_messages(db, chat_session, 2, 61)

    history = SessionManager(db).get_history_for_llm(chat_session.id, limit=50)

    assert history[0] == {"role": "system", "content": "latest summary"}
    assert [m["content"] for m in history[1:]] == [
        f"message {n}" for n in range(12, 62)
    ]
