"""Store calendar recurrence rules alongside their source events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_calendar_recurrence"
down_revision = "0009_calendar_events"


def upgrade() -> None:
    op.add_column("calendar_events", sa.Column("recurrence", JSONB(none_as_null=True)))
    op.execute("GRANT UPDATE (recurrence) ON calendar_events TO synapsex_runtime")


def downgrade() -> None:
    op.drop_column("calendar_events", "recurrence")
