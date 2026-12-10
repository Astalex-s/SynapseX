from alembic import context
from sqlalchemy import create_engine, pool

from synapsex.identity.database import database_url
from synapsex.modules.ai.conversations import conversations
from synapsex.modules.ai.ledger import budgets
from synapsex.modules.crm.schema import orders
from synapsex.modules.files.quarantine import files
from synapsex.modules.knowledge.articles import items
from synapsex.modules.knowledge.notes import notes
from synapsex.modules.notifications.schema import task_reminders
from synapsex.modules.planning.schema import inbox_items
from synapsex.modules.projects.schema import projects
from synapsex.modules.security.schema import audit_events

metadata = list(
    dict.fromkeys(
        (
            orders.metadata,
            inbox_items.metadata,
            audit_events.metadata,
            task_reminders.metadata,
            projects.metadata,
            notes.metadata,
            budgets.metadata,
            conversations.metadata,
            items.metadata,
            files.metadata,
        )
    )
)

migration_url = database_url("SYNAPSEX_MIGRATION_")
if migration_url is None:
    raise RuntimeError("Configure the migration database credentials")

if context.is_offline_mode():
    context.configure(url=migration_url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(migration_url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
