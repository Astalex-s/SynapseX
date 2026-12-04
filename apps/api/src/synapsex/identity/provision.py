import argparse
from getpass import getpass
from uuid import uuid4

from argon2 import PasswordHasher
from sqlalchemy import create_engine, insert

from .credentials import normalize_email
from .database import database_url
from .schema import memberships, users, workspaces


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision one owner and workspace")
    parser.add_argument("email")
    parser.add_argument("workspace")
    args = parser.parse_args()
    email = normalize_email(args.email)
    if not email or len(email) > 254 or not args.workspace.strip():
        parser.error("Provide an email and workspace name")

    url = database_url("SYNAPSEX_MIGRATION_")
    if url is None:
        parser.error("Configure the migration database credentials")
    password = getpass("Password: ")
    if len(password) < 12 or len(password) > 1024:
        parser.error("Use a password of 12 to 1024 characters")

    user_id, workspace_id = uuid4(), uuid4()
    password_hash = PasswordHasher().hash(password)
    engine = create_engine(url, hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(id=user_id, email=email, password_hash=password_hash)
        )
        connection.execute(insert(workspaces).values(id=workspace_id, name=args.workspace.strip()))
        connection.execute(
            insert(memberships).values(user_id=user_id, workspace_id=workspace_id, role="owner")
        )
    print(workspace_id)


if __name__ == "__main__":
    main()
