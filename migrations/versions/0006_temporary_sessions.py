"""Add temporary browser-session ownership and expiry.

Revision ID: 0006_temporary_sessions
Revises: 0005_video_progress
"""
from datetime import datetime, timedelta
from alembic import op
import sqlalchemy as sa

revision = "0006_temporary_sessions"
down_revision = "0005_video_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("session_id", sa.String(length=64), nullable=True))
    op.add_column("videos", sa.Column("session_expires_at", sa.DateTime(), nullable=True))
    op.create_index("ix_videos_session_id", "videos", ["session_id"], unique=False)
    op.create_index("ix_videos_session_expires_at", "videos", ["session_expires_at"], unique=False)
    op.get_bind().execute(
        sa.text("UPDATE videos SET session_id = :session_id, session_expires_at = :expires WHERE session_id IS NULL"),
        {"session_id": "legacy-expiring", "expires": datetime.utcnow() + timedelta(minutes=5)},
    )


def downgrade() -> None:
    op.drop_index("ix_videos_session_expires_at", table_name="videos")
    op.drop_index("ix_videos_session_id", table_name="videos")
    op.drop_column("videos", "session_expires_at")
    op.drop_column("videos", "session_id")
