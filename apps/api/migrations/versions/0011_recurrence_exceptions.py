"""Store overrides keyed by the original start of a recurring occurrence."""

import sqlalchemy as sa
from alembic import op

revision = "0011_recurrence_exceptions"
down_revision = "0010_calendar_recurrence"


def upgrade() -> None:
    op.create_table(
        "recurrence_exceptions",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("original_starts_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("title", sa.Text()),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["workspace_id", "event_id"],
            ["calendar_events.workspace_id", "calendar_events.id"],
            name="fk_recurrence_exception_event",
        ),
        sa.CheckConstraint(
            "(title IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR "
            "(title IS NOT NULL AND char_length(title) BETWEEN 1 AND 200 "
            "AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND ends_at > starts_at)",
            name="recurrence_exception_replacement",
        ),
    )
    op.create_index(
        "ix_recurrence_exceptions_workspace_start",
        "recurrence_exceptions",
        ["workspace_id", "starts_at", "event_id"],
    )
    op.execute("GRANT SELECT, INSERT ON recurrence_exceptions TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (title, starts_at, ends_at) ON recurrence_exceptions TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("recurrence_exceptions")
