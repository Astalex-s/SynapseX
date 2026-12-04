"""Store independently scheduled calendar events."""

import sqlalchemy as sa
from alembic import op

revision = "0009_calendar_events"
down_revision = "0008_task_archive"


def upgrade() -> None:
    op.create_table(
        "calendar_events",
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("creation_digest", sa.LargeBinary(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200", name="calendar_event_title_length"
        ),
        sa.CheckConstraint("ends_at > starts_at", name="calendar_event_time_order"),
        sa.CheckConstraint(
            "octet_length(creation_digest) = 32", name="calendar_event_digest_length"
        ),
        sa.CheckConstraint(
            "version > 0 AND updated_at >= created_at", name="calendar_event_version_time"
        ),
    )
    op.create_index(
        "ix_calendar_events_workspace_start", "calendar_events", ["workspace_id", "starts_at", "id"]
    )
    op.execute("GRANT SELECT, INSERT ON calendar_events TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (title, starts_at, ends_at, version, updated_at) "
        "ON calendar_events TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("calendar_events")
