"""SessionMessage CRUD and get_messages."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import delete
from sqlalchemy.orm import Query, Session as DBSession
from tessera_sdk.infra.repository import Repository

from app.models.session_message import SessionMessage
from app.schemas.session import MessageCreate
from uuid import UUID


class SessionMessageRepository(Repository):
    def __init__(self, db: DBSession) -> None:
        super().__init__(db)

    def create_message(self, session_id: UUID, data: MessageCreate) -> SessionMessage:
        dump = data.model_dump()
        extra = dump.pop("metadata", None)
        msg = SessionMessage(
            session_id=session_id,
            extra=extra,
            **dump,
        )
        self.db.add(msg)
        self.db.flush()
        self.db.refresh(msg)
        return msg

    def get_messages(
        self,
        session_id: UUID,
        limit: int = 100,
        offset: int = 0,
        include_tools: bool = True,
    ) -> List[SessionMessage]:
        query = (
            self.db.query(SessionMessage)
            .filter(SessionMessage.session_id == session_id)
            .order_by(SessionMessage.created_at)
            .offset(offset)
            .limit(limit)
        )
        # include_tools: if False, filter out tool-related messages (e.g. by metadata)
        # For now we don't have tool messages; leave as-is.
        return query.all()

    def get_recent_messages(self, session_id: UUID, limit: int) -> List[SessionMessage]:
        """Get the newest messages of a session, oldest first."""
        newest_first = (
            self.db.query(SessionMessage)
            .filter(SessionMessage.session_id == session_id)
            .order_by(SessionMessage.created_at.desc())
            .limit(limit)
            .all()
        )
        return newest_first[::-1]

    def get_latest_summary(self, session_id: UUID) -> Optional[SessionMessage]:
        """Get the newest compaction summary of a session."""
        return (
            self.db.query(SessionMessage)
            .filter(
                SessionMessage.session_id == session_id,
                SessionMessage.extra["compact_summary"].astext == "true",
            )
            .order_by(SessionMessage.created_at.desc())
            .first()
        )

    def get_messages_query(self, session_id: UUID) -> Query[SessionMessage]:
        """Get a query for messages of a session (for pagination)."""
        return (
            self.db.query(SessionMessage)
            .filter(SessionMessage.session_id == session_id)
            .order_by(SessionMessage.created_at)
        )

    def delete_messages_for_session(self, session_id: UUID) -> int:
        result = self._execute_mutation(
            delete(SessionMessage).where(SessionMessage.session_id == session_id)
        )
        return result.rowcount

    def get_message_count(self, session_id: UUID) -> int:
        return (
            self.db.query(SessionMessage)
            .filter(SessionMessage.session_id == session_id)
            .count()
        )
