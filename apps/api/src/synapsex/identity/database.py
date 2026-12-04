from os import environ
from pathlib import Path

from sqlalchemy import URL


def database_url(prefix: str = "SYNAPSEX_") -> str | URL | None:
    if explicit := environ.get(f"{prefix}DATABASE_URL"):
        return explicit
    if password_path := environ.get(f"{prefix}DB_PASSWORD_FILE"):
        return URL.create(
            "postgresql+psycopg",
            username=environ[f"{prefix}DB_USER"],
            password=Path(password_path).read_text(encoding="utf-8").strip(),
            host=environ[f"{prefix}DB_HOST"],
            database=environ[f"{prefix}DB_NAME"],
        )
    return None
