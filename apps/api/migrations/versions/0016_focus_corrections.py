"""Keep manual focus adjustments separate from measured time."""

import sqlalchemy as sa
from alembic import op

revision = "0016_focus_corrections"
down_revision = "0015_focus_sessions"


def upgrade() -> None:
    op.add_column("focus_sessions", sa.Column("corrected_seconds", sa.Integer()))
    op.create_check_constraint(
        "focus_corrected_duration", "focus_sessions", "corrected_seconds BETWEEN 0 AND 86400"
    )
    op.create_unique_constraint(
        "uq_focus_person_session", "focus_sessions", ["workspace_id", "user_id", "id"]
    )
    op.create_table(
        "focus_corrections",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.BigInteger(), primary_key=True),
        sa.Column("previous_ms", sa.BigInteger(), nullable=False),
        sa.Column("corrected_seconds", sa.Integer(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id", "session_id"],
            ["focus_sessions.workspace_id", "focus_sessions.user_id", "focus_sessions.id"],
            name="fk_focus_correction_session",
        ),
    )
    op.execute("GRANT SELECT, INSERT ON focus_corrections TO synapsex_runtime")
    op.execute("GRANT UPDATE (corrected_seconds) ON focus_sessions TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("focus_corrections")
    op.drop_constraint("uq_focus_person_session", "focus_sessions", type_="unique")
    op.drop_constraint("focus_corrected_duration", "focus_sessions", type_="check")
    op.drop_column("focus_sessions", "corrected_seconds")
