"""make the session key unique among active sessions only

Revision ID: f6a7b8c9d0e1
Revises: ecda3d72346e
Create Date: 2027-01-01 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "ecda3d72346e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index("ix_sessions_session_key", table_name="sessions")
    op.create_index(
        "ix_sessions_session_key",
        "sessions",
        ["session_key"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Downgrade schema.

    Fails if a session has been reset or replaced since the upgrade, because
    the deleted and active rows then share a key.
    """
    op.drop_index("ix_sessions_session_key", table_name="sessions")
    op.create_index("ix_sessions_session_key", "sessions", ["session_key"], unique=True)
