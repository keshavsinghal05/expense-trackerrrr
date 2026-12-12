import importlib

import pytest
from sqlalchemy import create_engine, inspect, text

from bash.database import normalize_database_url
from bash.migrations import run_migrations


def test_migration_adds_columns_and_keeps_data(tmp_path):
    """Simulates the OLD database (no role/is_active columns) with existing rows."""
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR NOT NULL UNIQUE, "
                          "email VARCHAR NOT NULL UNIQUE, password VARCHAR NOT NULL)"))
        conn.execute(text("CREATE TABLE expenses (id INTEGER PRIMARY KEY, amount FLOAT, category VARCHAR, "
                          "description VARCHAR, expense_date DATE, owner_id INTEGER REFERENCES users(id))"))
        conn.execute(text("INSERT INTO users VALUES (1, 'old', 'old@example.com', 'hash')"))
        conn.execute(text("INSERT INTO expenses VALUES (1, 5.0, 'Food', 'x', '2026-01-01', 1)"))

    assert set(run_migrations(engine)) == {"role", "is_active", "created_at"}
    assert run_migrations(engine) == []  # second run is a no-op

    with engine.connect() as conn:
        row = conn.execute(text("SELECT username, role, is_active FROM users")).one()
        assert tuple(row) == ("old", "user", 1)
        assert conn.execute(text("SELECT COUNT(*) FROM expenses")).scalar() == 1
    assert "ix_expenses_owner_id" in {ix["name"] for ix in inspect(engine).get_indexes("expenses")}


@pytest.mark.parametrize("raw,expected", [
    ("postgres://u:p@h/db", "postgresql+psycopg2://u:p@h/db"),
    ("postgresql://u:p@h/db", "postgresql+psycopg2://u:p@h/db"),
    ("sqlite:///x.db", "sqlite:///x.db"),
])
def test_database_url_normalized(raw, expected):
    assert normalize_database_url(raw) == expected


def test_production_requires_secret_key(monkeypatch):
    import bash.config as config
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        importlib.reload(config)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-long-enough-1234567890")
    importlib.reload(config)
