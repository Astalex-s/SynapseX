from collections.abc import Callable
from datetime import UTC, datetime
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
    DateTime,
    Engine,
    ForeignKey,
    Table,
    Text,
    Uuid,
    select,
    text,
    update,
)

from synapsex.api_contract import UtcDateTime
from synapsex.identity.schema import metadata
from synapsex.modules.planning.inbox import IdempotencyConflict

from .inspection import MAX_FILE_BYTES, inspect_file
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
    state: Literal["quarantined", "clean", "rejected"] = "quarantined"


class FilePage(BaseModel):
    items: list[QuarantinedFile]
    next_cursor: UUID | None


class FileNotFound(Exception):
    pass


class FileNotClean(Exception):
    pass


class FileIntegrityError(Exception):
    pass


class Quarantine:
    def __init__(
        self, engine: Engine, root: Path, scanner: Callable[[bytes], ScanVerdict] | None = None
    ) -> None:
        self.engine = engine
        self.root = root.resolve()
        self.scanner = scanner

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

    def _load(self, scope: UUID, key: UUID) -> tuple[QuarantinedFile, UUID]:
        with self.engine.connect() as database:
            row = (
                database.execute(
                    select(files).where(files.c.workspace_id == scope, files.c.id == key)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise FileNotFound
        return QuarantinedFile.model_validate(row), row.storage_key

    def scan(self, scope: UUID, key: UUID) -> QuarantinedFile:
        record, storage_key = self._load(scope, key)
        if record.state != "quarantined":
            return record
        if self.scanner is None:
            raise ScanUnavailable
        # The scanner runs without an open database transaction. Concurrent results can
        # upgrade quarantine once, while a positive detection always overrides a clean result.
        verdict = self.scanner(self._read_bytes(scope, storage_key, record))
        with self.engine.begin() as database:
            conditions = (files.c.workspace_id == scope, files.c.id == key)
            statement = update(files).where(*conditions, files.c.state == "quarantined")
            if verdict == "rejected":
                statement = update(files).where(*conditions, files.c.state != "rejected")
            row = (
                database.execute(statement.values(state=verdict).returning(files))
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = database.execute(select(files).where(*conditions)).mappings().one()
        return QuarantinedFile.model_validate(row)

    def download(self, scope: UUID, key: UUID) -> tuple[QuarantinedFile, bytes]:
        record, storage_key = self._load(scope, key)
        if record.state != "clean":
            raise FileNotClean
        return record, self._read_bytes(scope, storage_key, record)

    def list(self, scope: UUID, after: UUID | None, limit: int) -> FilePage:
        query = select(files).where(files.c.workspace_id == scope)
        if after is not None:
            query = query.where(files.c.id < after)
        with self.engine.connect() as database:
            rows = (
                database.execute(query.order_by(files.c.id.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
        return FilePage(
            items=[QuarantinedFile.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def store(self, scope: UUID, key: UUID, name: str, data: bytes) -> QuarantinedFile:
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
