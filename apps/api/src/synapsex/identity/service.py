from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from sqlalchemy import Engine, insert, select, update

from .credentials import new_session_token, normalize_email, token_digest, verify_password
from .schema import memberships, sessions, users, workspaces


@dataclass(frozen=True)
class Identity:
    user_id: UUID
    email: str


@dataclass(frozen=True)
class Workspace:
    id: UUID
    name: str
    role: str


class IdentityService:
    def __init__(self, engine: Engine, session_lifetime: timedelta) -> None:
        self.engine = engine
        self.session_lifetime = session_lifetime
        self.hasher = PasswordHasher()
        # A missing account still incurs the same password verification cost.
        self.dummy_hash = self.hasher.hash(new_session_token())

    def login(self, email: str, password: str, current_token: str | None) -> str | None:
        with self.engine.connect() as connection:
            user = connection.execute(
                select(users.c.id, users.c.password_hash, users.c.disabled_at).where(
                    users.c.email == normalize_email(email)
                )
            ).one_or_none()

        stored_hash = self.dummy_hash if user is None else user.password_hash
        if not verify_password(self.hasher, stored_hash, password):
            return None
        if user is None or user.disabled_at is not None:
            return None

        token = new_session_token()
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            if current_token:
                # Revoke the presented token and issue its replacement atomically.
                connection.execute(
                    update(sessions)
                    .where(
                        sessions.c.token_digest == token_digest(current_token),
                        sessions.c.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
            connection.execute(
                insert(sessions).values(
                    id=uuid4(),
                    user_id=user.id,
                    token_digest=token_digest(token),
                    created_at=now,
                    expires_at=now + self.session_lifetime,
                )
            )
        return token

    def authenticate(self, token: str) -> Identity | None:
        statement = (
            select(users.c.id, users.c.email)
            .join(sessions, sessions.c.user_id == users.c.id)
            .where(
                sessions.c.token_digest == token_digest(token),
                sessions.c.expires_at > datetime.now(UTC),
                sessions.c.revoked_at.is_(None),
                users.c.disabled_at.is_(None),
            )
        )
        with self.engine.connect() as connection:
            user = connection.execute(statement).one_or_none()
        return None if user is None else Identity(user.id, user.email)

    def verify_current_password(self, user_id: UUID, password: str) -> bool:
        with self.engine.connect() as connection:
            stored = connection.execute(
                select(users.c.password_hash).where(
                    users.c.id == user_id, users.c.disabled_at.is_(None)
                )
            ).scalar_one_or_none()
        return (
            verify_password(self.hasher, stored or self.dummy_hash, password) and stored is not None
        )

    def logout(self, token: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(sessions)
                .where(
                    sessions.c.token_digest == token_digest(token),
                    sessions.c.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(UTC))
            )

    def visible_workspaces(
        self, user_id: UUID, *, workspace_id: UUID | None = None, after: UUID | None = None
    ) -> list[Workspace]:
        statement = (
            select(workspaces.c.id, workspaces.c.name, memberships.c.role)
            .join(memberships, memberships.c.workspace_id == workspaces.c.id)
            .where(memberships.c.user_id == user_id)
        )
        if workspace_id is not None:
            statement = statement.where(workspaces.c.id == workspace_id)
        if after is not None:
            statement = statement.where(workspaces.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(statement.order_by(workspaces.c.id).limit(100))
            return [Workspace(row.id, row.name, row.role) for row in rows]
