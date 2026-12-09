"""Associate files with typed workspace records."""

from alembic import op
from sqlalchemy import Column, ForeignKeyConstraint, Uuid

revision = "0028_file_links"
down_revision = "0027_file_scan"


def upgrade() -> None:
    for kind, target in (("note", "notes"), ("project", "projects"), ("order", "orders")):
        table = f"{kind}_files"
        op.create_table(
            table,
            Column("workspace_id", Uuid, primary_key=True),
            Column("target_id", Uuid, primary_key=True),
            Column("file_id", Uuid, primary_key=True),
            ForeignKeyConstraint(
                ["workspace_id", "target_id"],
                [f"{target}.workspace_id", f"{target}.id"],
                name=f"fk_{table}_target",
            ),
            ForeignKeyConstraint(
                ["workspace_id", "file_id"],
                ["files.workspace_id", "files.id"],
                name=f"fk_{table}_file",
            ),
        )
        op.create_index(f"ix_{table}_file", table, ["workspace_id", "file_id"])
        op.execute(f"GRANT SELECT, INSERT, DELETE ON {table} TO synapsex_runtime")


def downgrade() -> None:
    for table in ("order_files", "project_files", "note_files"):
        op.drop_table(table)
