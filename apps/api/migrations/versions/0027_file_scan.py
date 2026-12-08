"""Persist antivirus decisions for uploaded files."""

from alembic import op
from sqlalchemy import Column, Text, text

revision = "0027_file_scan"
down_revision = "0026_file_quarantine"


def upgrade() -> None:
    op.add_column(
        "files", Column("state", Text, nullable=False, server_default=text("'quarantined'"))
    )
    op.create_check_constraint(
        "file_scan_state", "files", "state IN ('quarantined', 'clean', 'rejected')"
    )
    op.execute("GRANT UPDATE (state) ON files TO synapsex_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (state) ON files FROM synapsex_runtime")
    op.drop_constraint("file_scan_state", "files", type_="check")
    op.drop_column("files", "state")
