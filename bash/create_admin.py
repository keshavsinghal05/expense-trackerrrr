"""
Command-line tool to manage administrator accounts.

There is deliberately NO default admin and NO way to become admin from the
website. Run one of these from the project folder (locally, or in Render's
"Shell" tab with the production DATABASE_URL set):

    python -m bash.create_admin promote <username>   # make an existing user an admin
    python -m bash.create_admin create  <username>   # new admin; asks for email + password
    python -m bash.create_admin demote  <username>   # turn an admin back into a normal user
    python -m bash.create_admin list                 # show all admins

Passwords are typed at a hidden prompt (never passed on the command line, so
they don't end up in shell history) and stored as bcrypt hashes.
"""
import argparse
import getpass
import sys

from .auth import hash_password
from .database import Base, SessionLocal, engine
from .migrations import run_migrations
from . import models


def _prepare_db():
    Base.metadata.create_all(bind=engine)
    run_migrations(engine)


def _find(db, username):
    return db.query(models.User).filter(models.User.username == username).first()


def promote(username: str) -> int:
    with SessionLocal() as db:
        user = _find(db, username)
        if not user:
            print(f"No user named '{username}'. Register on the website first, or use 'create'.")
            return 1
        user.role = models.ROLE_ADMIN
        user.is_active = True
        db.commit()
    print(f"'{username}' is now an administrator.")
    return 0


def demote(username: str) -> int:
    with SessionLocal() as db:
        user = _find(db, username)
        if not user:
            print(f"No user named '{username}'.")
            return 1
        remaining = db.query(models.User).filter(
            models.User.role == models.ROLE_ADMIN, models.User.id != user.id
        ).count()
        if user.is_admin and remaining == 0:
            print("Refusing: this is the last administrator.")
            return 1
        user.role = models.ROLE_USER
        db.commit()
    print(f"'{username}' is now a normal user.")
    return 0


def create(username: str) -> int:
    with SessionLocal() as db:
        if _find(db, username):
            print(f"'{username}' already exists. Use 'promote' instead.")
            return 1

        email = input("Email: ").strip().lower()
        if "@" not in email:
            print("Invalid email.")
            return 1
        if db.query(models.User).filter(models.User.email == email).first():
            print("That email is already registered.")
            return 1

        password = getpass.getpass("Password (min 12 chars, hidden): ")
        if len(password) < 12:
            print("Admin password must be at least 12 characters.")
            return 1
        if len(password.encode("utf-8")) > 72:
            print("Password too long (max 72 bytes).")
            return 1
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.")
            return 1

        db.add(models.User(
            username=username,
            email=email,
            password=hash_password(password),
            role=models.ROLE_ADMIN,
            is_active=True,
        ))
        db.commit()
    print(f"Administrator '{username}' created.")
    return 0


def list_admins() -> int:
    with SessionLocal() as db:
        admins = db.query(models.User).filter(models.User.role == models.ROLE_ADMIN).all()
        if not admins:
            print("No administrators yet.")
        for a in admins:
            print(f"{a.id}\t{a.username}\t{a.email}\t{'active' if a.is_active else 'disabled'}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bash.create_admin", description="Manage admin accounts")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("promote", "create", "demote"):
        sub.add_parser(name).add_argument("username")
    sub.add_parser("list")
    args = parser.parse_args(argv)

    _prepare_db()

    if args.command == "promote":
        return promote(args.username)
    if args.command == "demote":
        return demote(args.username)
    if args.command == "create":
        return create(args.username)
    return list_admins()


if __name__ == "__main__":
    sys.exit(main())
