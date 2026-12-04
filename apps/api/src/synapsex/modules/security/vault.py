from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Connection, Engine, insert, select

from synapsex.api_contract import UtcDateTime

from .encryption import Keyring, Purpose, SealedSecret, SecretUnavailable
from .schema import ai_keys, audit_events, vault_entries

Action = Literal["vault.create", "vault.reveal", "ai_key.create"]
Outcome = Literal["success", "denied", "error"]


class VaultEntry(BaseModel):
    id: UUID
    label: str
    created_at: UtcDateTime


class AuditEvent(BaseModel):
    id: UUID
    actor_id: UUID
    object_id: UUID
    action: Action
    result: Outcome
    occurred_at: UtcDateTime


class VaultPage(BaseModel):
    items: list[VaultEntry]
    next_cursor: UUID | None


class AuditPage(BaseModel):
    items: list[AuditEvent]
    next_cursor: UUID | None


class EntryNotFound(Exception):
    pass


class ReauthenticationFailed(Exception):
    pass


def audit(
    connection: Connection, scope: UUID, actor: UUID, entry: UUID, action: Action, result: Outcome
) -> None:
    connection.execute(
        insert(audit_events).values(
            id=uuid4(),
            workspace_id=scope,
            actor_id=actor,
            object_id=entry,
            action=action,
            result=result,
            occurred_at=datetime.now(UTC),
        )
    )


class Vault:
    def __init__(self, engine: Engine, keyring: Keyring) -> None:
        self.engine = engine
        self.keyring = keyring

    def create(
        self, scope: UUID, actor: UUID, purpose: Purpose, label: str, secret: str
    ) -> VaultEntry:
        entry = VaultEntry(id=uuid4(), label=label, created_at=datetime.now(UTC))
        action: Action = "vault.create" if purpose == "vault" else "ai_key.create"
        table = vault_entries if purpose == "vault" else ai_keys
        sealed = self.keyring.seal(purpose, scope, entry.id, secret)
        with self.engine.begin() as connection:
            connection.execute(
                insert(table).values(
                    **entry.model_dump(),
                    workspace_id=scope,
                    key_version=sealed.version,
                    ciphertext=sealed.ciphertext,
                    nonce=sealed.nonce,
                )
            )
            audit(connection, scope, actor, entry.id, action, "success")
        return entry

    def reveal(self, scope: UUID, actor: UUID, entry: UUID, password_confirmed: bool) -> str:
        value: str | None = None
        failure: EntryNotFound | SecretUnavailable | None = None
        with self.engine.begin() as connection:
            if not password_confirmed:
                audit(connection, scope, actor, entry, "vault.reveal", "denied")
            else:
                row = connection.execute(
                    select(
                        vault_entries.c.ciphertext,
                        vault_entries.c.nonce,
                        vault_entries.c.key_version,
                    ).where(vault_entries.c.workspace_id == scope, vault_entries.c.id == entry)
                ).one_or_none()
                if row is None:
                    audit(connection, scope, actor, entry, "vault.reveal", "denied")
                    failure = EntryNotFound()
                else:
                    try:
                        value = self.keyring.open(
                            "vault",
                            scope,
                            entry,
                            SealedSecret(row.ciphertext, row.nonce, row.key_version),
                        )
                    except SecretUnavailable as error:
                        audit(connection, scope, actor, entry, "vault.reveal", "error")
                        failure = error
                    else:
                        # Commit the audit before returning plaintext to the caller.
                        audit(connection, scope, actor, entry, "vault.reveal", "success")
        if failure is not None:
            raise failure
        if value is None:
            raise ReauthenticationFailed
        return value

    def list_entries(self, scope: UUID, after: UUID | None, limit: int) -> VaultPage:
        table = vault_entries
        query = select(table.c.id, table.c.label, table.c.created_at).where(
            table.c.workspace_id == scope
        )
        if after is not None:
            query = query.where(table.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(table.c.id).limit(limit + 1)).mappings().all()
        return VaultPage(
            items=[VaultEntry.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def list_audit(self, scope: UUID, after: UUID | None, limit: int) -> AuditPage:
        table = audit_events
        query = select(table).where(table.c.workspace_id == scope)
        if after is not None:
            query = query.where(table.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(table.c.id).limit(limit + 1)).mappings().all()
        return AuditPage(
            items=[AuditEvent.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )
