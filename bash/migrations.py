"""
Tiny, safe schema migration.

`Base.metadata.create_all()` creates missing TABLES but never adds new COLUMNS
to a table that already exists. This module adds the columns introduced for the
admin panel (role, is_active, created_at) to an existing `users` table.

It is:
  * additive only   - it never drops or rewrites columns or data,
  * idempotent      - running it twice does nothing the second time,
  * portable        - works on SQLite (local) and PostgreSQL (production).

Existing users become role='user' and is_active=true.
"""
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .config import logger


def _user_column_ddl(dialect: str) -> dict:
    true_literal = "1" if dialect == "sqlite" else "TRUE"
    timestamp = "DATETIME" if dialect == "sqlite" else "TIMESTAMP"
    return {
        "role": "VARCHAR(20) NOT NULL DEFAULT 'user'",
        "is_active": f"BOOLEAN NOT NULL DEFAULT {true_literal}",
        "created_at": f"{timestamp} NULL",
    }


def run_migrations(engine: Engine) -> list:
    """Add any missing columns. Returns the list of columns that were added."""
    inspector = inspect(engine)

    if "users" not in inspector.get_table_names():
        return []  # brand-new database: create_all() already made the full table

    existing = {col["name"] for col in inspector.get_columns("users")}
    added = []

    with engine.begin() as conn:
        for column, ddl in _user_column_ddl(engine.dialect.name).items():
            if column not in existing:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {column} {ddl}"))
                added.append(column)

        if "expenses" in inspector.get_table_names():
            indexes = {ix["name"] for ix in inspector.get_indexes("expenses")}
            if "ix_expenses_owner_id" not in indexes:
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_expenses_owner_id ON expenses (owner_id)"))

    if added:
        logger.warning("Database migrated: added users columns %s", ", ".join(added))

    return added
