import os

import psycopg
from conftest import alembic


def test_upgrade_and_rollback(postgres, monkeypatch):
    """Ends migrated, so it can run before or after the tests that share this database."""
    monkeypatch.setitem(os.environ, "PGUSER", "app")
    monkeypatch.setitem(os.environ, "PGPASSWORD", "owner")
    alembic("upgrade", "head")
    alembic("downgrade", "base")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        left = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
        assert left == [("alembic_version",)]
        assert not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'service'").fetchall()
    alembic("upgrade", "head")
