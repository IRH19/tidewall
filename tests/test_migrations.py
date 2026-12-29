import os

import psycopg
from conftest import alembic


def test_upgrade_and_rollback(postgres, monkeypatch):
    """Ends migrated, so it can run before or after the tests that share this database."""
    monkeypatch.setitem(os.environ, "PGUSER", "app")
    monkeypatch.setitem(os.environ, "PGPASSWORD", "owner")
    alembic("upgrade", "head")
    # Decisions of Phase 1 survive the way up, and later ones the way down.
    alembic("downgrade", "0001")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        conn.execute("TRUNCATE decisions CASCADE")
        conn.execute(
            "INSERT INTO decisions VALUES (gen_random_uuid(), 'c', 'k', '', '', '1111', '', '2222',"
            " 1, 'MYR', '{}', 'phase1-1', 100, 'HOLD', '{}')"
        )
    alembic("upgrade", "head")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        row = conn.execute(
            "SELECT initiated_at = created_at, rule_version, policy_version FROM decisions"
        ).fetchone()
        assert row == (True, "phase1-1", None)
        conn.execute("UPDATE decisions SET rule_version = NULL, policy_version = 2")
    alembic("downgrade", "0002")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        assert conn.execute("SELECT version FROM policies").fetchall() == [(1,)]
    alembic("downgrade", "0001")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        assert conn.execute("SELECT rule_version FROM decisions").fetchall() == [("policy-2",)]
    alembic("downgrade", "base")
    with psycopg.connect(f"{postgres} dbname=app") as conn:
        left = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
        assert left == [("alembic_version",)]
        assert not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'service'").fetchall()
    alembic("upgrade", "head")
