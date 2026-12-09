from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from os import fsync
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    RowMapping,
    Table,
    Text,
    Uuid,
    delete,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.identity.schema import metadata
from synapsex.modules.planning.inbox import IdempotencyConflict

from .inspection import MAX_FILE_BYTES, inspect_file
from .links import Target, file_access, links, require_target
from .scanner import ScanUnavailable, ScanVerdict

files = Table(
    "files",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("size", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("storage_key", Uuid, nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trashed_at", DateTime(timezone=True)),
    Column("state", Text, nullable=False, server_default=text("'quarantined'")),
    CheckConstraint("state IN ('quarantined', 'clean', 'rejected')", name="file_scan_state"),
)


class QuarantinedFile(BaseModel):
    id: UUID
    name: str
    media_type: str
    size: int
    sha256: str
    created_at: UtcDateTime
    trashed_at: UtcDateTime | None = None
    state: Literal["quarantined", "clean", "rejected"] = "quarantined"


class FilePage(BaseModel):
    items: list[QuarantinedFile]
    next_cursor: UUID | None
    retention_days: int | None = None
    purge_before: UtcDateTime | None = None


class FileNotFound(Exception):
    pass


class FileNotClean(Exception):
    pass


class FileIntegrityError(Exception):
    pass


class FileInUse(Exception):
    pass


class FileRetentionActive(Exception):
    pass


class Quarantine:
    def __init__(
        self,
        engine: Engine,
        root: Path,
        scanner: Callable[[bytes], ScanVerdict] | None = None,
        *,
        retention: timedelta | None = None,
    ) -> None:
        self.engine = engine
        self.root = root.resolve()
        self.scanner = scanner
        self.retention = retention

    def _lock_unlinked(
        self, database: Connection, scope: UUID, actor: UUID, key: UUID
    ) -> RowMapping:
        row = (
            database.execute(
                select(files)
                .where(files.c.workspace_id == scope, files.c.id == key)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise FileNotFound
        if (
            database.scalar(
                select(files.c.id).where(
                    files.c.workspace_id == scope,
                    files.c.id == key,
                    file_access(scope, actor, files.c.id),
                )
            )
            is None
        ):
            raise FileNotFound
        # Link writers lock the same file first. Check every attachment table after locking.
        for table in links.values():
            if (
                database.scalar(
                    select(table.c.file_id)
                    .where(table.c.workspace_id == scope, table.c.file_id == key)
                    .limit(1)
                )
                is not None
            ):
                raise FileInUse
        return row

    def change_trash(self, scope: UUID, actor: UUID, key: UUID, trashed: bool) -> QuarantinedFile:
        with self.engine.begin() as database:
            row = self._lock_unlinked(database, scope, actor, key)
            if (row.trashed_at is not None) != trashed:
                if not trashed:
                    self._read_bytes(scope, row.storage_key, QuarantinedFile.model_validate(row))
                row = (
                    database.execute(
                        update(files)
                        .where(files.c.workspace_id == scope, files.c.id == key)
                        .values(trashed_at=datetime.now(UTC) if trashed else None)
                        .returning(files)
                    )
                    .mappings()
                    .one()
                )
        return QuarantinedFile.model_validate(row)

    def purge(self, scope: UUID, actor: UUID, key: UUID) -> None:
        with self.engine.begin() as database:
            row = self._lock_unlinked(database, scope, actor, key)
            if (
                self.retention is None
                or row.trashed_at is None
                or datetime.now(UTC) < row.trashed_at + self.retention
            ):
                raise FileRetentionActive
            # Bytes are removed before the catalog row. If commit fails, another purge
            # can finish safely and restore refuses to activate a missing file.
            (self.root / str(scope) / str(row.storage_key)).unlink(missing_ok=True)
            database.execute(delete(files).where(files.c.workspace_id == scope, files.c.id == key))

    def _read_bytes(self, scope: UUID, storage_key: UUID, record: QuarantinedFile) -> bytes:
        with (self.root / str(scope) / str(storage_key)).open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
        if (
            len(data) > MAX_FILE_BYTES
            or len(data) != record.size
            or sha256(data).hexdigest() != record.sha256
        ):
            raise FileIntegrityError
        return data

    def _load(
        self, scope: UUID, actor: UUID, key: UUID, *, write: bool = False
    ) -> tuple[QuarantinedFile, UUID]:
        with self.engine.connect() as database:
            row = (
                database.execute(
                    select(files).where(
                        files.c.workspace_id == scope,
                        files.c.id == key,
                        files.c.trashed_at.is_(None),
                        file_access(scope, actor, files.c.id, write=write),
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise FileNotFound
        return QuarantinedFile.model_validate(row), row.storage_key

    def scan(self, scope: UUID, actor: UUID, key: UUID) -> QuarantinedFile:
        record, storage_key = self._load(scope, actor, key, write=True)
        if record.state != "quarantined":
            return record
        if self.scanner is None:
            raise ScanUnavailable
        # The scanner runs without an open database transaction. Concurrent results can
        # upgrade quarantine once, while a positive detection always overrides a clean result.
        verdict = self.scanner(self._read_bytes(scope, storage_key, record))
        with self.engine.begin() as database:
            conditions = (
                files.c.workspace_id == scope,
                files.c.id == key,
                files.c.trashed_at.is_(None),
                file_access(scope, actor, files.c.id, write=True),
            )
            statement = update(files).where(*conditions, files.c.state == "quarantined")
            if verdict == "rejected":
                statement = update(files).where(*conditions, files.c.state != "rejected")
            row = (
                database.execute(statement.values(state=verdict).returning(files))
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = database.execute(select(files).where(*conditions)).mappings().one_or_none()
                if row is None:
                    raise FileNotFound
        return QuarantinedFile.model_validate(row)

    def download(self, scope: UUID, actor: UUID, key: UUID) -> tuple[QuarantinedFile, bytes]:
        record, storage_key = self._load(scope, actor, key)
        if record.state != "clean":
            raise FileNotClean
        return record, self._read_bytes(scope, storage_key, record)

    def list(
        self,
        scope: UUID,
        actor: UUID,
        after: UUID | None,
        limit: int,
        *,
        target: tuple[Target, UUID] | None = None,
        attachable: bool = False,
        trash: bool = False,
    ) -> FilePage:
        query = select(files).where(
            files.c.workspace_id == scope,
            file_access(scope, actor, files.c.id, write=attachable),
            files.c.trashed_at.is_not(None) if trash else files.c.trashed_at.is_(None),
        )
        if attachable:
            query = query.where(files.c.state == "clean")
        if after is not None:
            query = query.where(files.c.id < after)
        with self.engine.connect() as database:
            if target:
                kind, target_id = target
                require_target(database, scope, actor, kind, target_id)
                link = links[kind].c
                query = query.where(
                    select(link.file_id)
                    .where(
                        link.workspace_id == scope,
                        link.target_id == target_id,
                        link.file_id == files.c.id,
                    )
                    .exists()
                )
            rows = (
                database.execute(query.order_by(files.c.id.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
        return FilePage(
            retention_days=self.retention.days if self.retention is not None else None,
            purge_before=datetime.now(UTC) - self.retention
            if trash and self.retention is not None
            else None,
            items=[QuarantinedFile.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def change_link(
        self, scope: UUID, actor: UUID, kind: Target, target_id: UUID, key: UUID, linked: bool
    ) -> None:
        table = links[kind]
        with self.engine.begin() as database:
            # Lock before checking existing links so concurrent mutations cannot widen access.
            locked = database.scalar(
                select(files.c.id)
                .where(files.c.workspace_id == scope, files.c.id == key)
                .with_for_update()
            )
            if locked is None:
                raise FileNotFound
            require_target(database, scope, actor, kind, target_id, write=True)
            state = database.scalar(
                select(files.c.state).where(
                    files.c.workspace_id == scope,
                    files.c.id == key,
                    files.c.trashed_at.is_(None),
                    file_access(scope, actor, files.c.id, write=True),
                )
            )
            if state is None:
                raise FileNotFound
            if linked and state != "clean":
                raise FileNotClean
            if linked:
                database.execute(
                    insert(table)
                    .values(workspace_id=scope, target_id=target_id, file_id=key)
                    .on_conflict_do_nothing()
                )
            else:
                database.execute(
                    delete(table).where(
                        table.c.workspace_id == scope,
                        table.c.target_id == target_id,
                        table.c.file_id == key,
                    )
                )

    def store(self, scope: UUID, actor: UUID, key: UUID, name: str, data: bytes) -> QuarantinedFile:
        media_type = inspect_file(name, data)
        digest = sha256(data).hexdigest()
        with self.engine.begin() as database:
            # Serialize retries for one workspace/key before touching the local filesystem.
            database.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:token, 0))"),
                {"token": f"synapsex:file:{scope}:{key}"},
            )
            previous = (
                database.execute(
                    select(files).where(files.c.workspace_id == scope, files.c.id == key)
                )
                .mappings()
                .one_or_none()
            )
            if previous is not None:
                if (
                    database.scalar(
                        select(files.c.id).where(
                            files.c.workspace_id == scope,
                            files.c.id == key,
                            file_access(scope, actor, files.c.id, write=True),
                        )
                    )
                    is None
                ):
                    raise FileNotFound
                if (previous.name, previous.sha256) != (name, digest):
                    raise IdempotencyConflict
                return QuarantinedFile.model_validate(previous)
            directory = self.root / str(scope)
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            storage_key = uuid4()
            path = directory / str(storage_key)
            record = QuarantinedFile(
                id=key,
                name=name,
                media_type=media_type,
                size=len(data),
                sha256=digest,
                created_at=datetime.now(UTC),
            )
            # Store metadata in the transaction first. It remains invisible until writing succeeds.
            database.execute(
                files.insert().values(
                    workspace_id=scope,
                    storage_key=storage_key,
                    **record.model_dump(),
                )
            )
            with path.open("xb") as target:
                target.write(data)
                target.flush()
                fsync(target.fileno())
        return record
