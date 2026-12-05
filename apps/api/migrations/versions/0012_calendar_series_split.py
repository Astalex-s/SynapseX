"""Keep a fixed boundary between successive segments of a calendar series."""

import sqlalchemy as sa
from alembic import op

revision = "0012_calendar_series_split"
down_revision = "0011_recurrence_exceptions"


def upgrade() -> None:
    op.add_column("calendar_events", sa.Column("occurrences_from", sa.DateTime(timezone=True)))
    op.add_column("calendar_events", sa.Column("occurrences_before", sa.DateTime(timezone=True)))
    op.execute("GRANT UPDATE (occurrences_before) ON calendar_events TO synapsex_runtime")


def downgrade() -> None:
    op.drop_column("calendar_events", "occurrences_before")
    op.drop_column("calendar_events", "occurrences_from")
