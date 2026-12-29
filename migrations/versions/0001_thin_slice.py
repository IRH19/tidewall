"""Decisions, outbox and alerts, with a role that cannot change history."""

import os

from alembic import op
from psycopg import sql

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE decisions (
            id uuid PRIMARY KEY,
            client_id text NOT NULL,
            idempotency_key text NOT NULL,
            request_hash text NOT NULL,
            sender_token text NOT NULL,
            sender_last4 text NOT NULL,
            receiver_token text NOT NULL,
            receiver_last4 text NOT NULL,
            amount_minor bigint NOT NULL CHECK (amount_minor > 0),
            currency text NOT NULL,
            features jsonb NOT NULL,
            rule_version text NOT NULL,
            score smallint NOT NULL CHECK (score BETWEEN 0 AND 100),
            action text NOT NULL CHECK (action IN ('ALLOW', 'WARN', 'HOLD')),
            reasons text[] NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (client_id, idempotency_key)
        );
        CREATE INDEX decisions_payee ON decisions (sender_token, receiver_token);

        CREATE TABLE outbox (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id uuid NOT NULL UNIQUE,
            topic text NOT NULL,
            key text NOT NULL,
            payload jsonb NOT NULL,
            traceparent text,
            created_at timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz
        );
        CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL;

        CREATE TABLE alerts (
            seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            id uuid NOT NULL UNIQUE,
            decision_id uuid NOT NULL UNIQUE REFERENCES decisions,
            opened_at timestamptz NOT NULL DEFAULT now(),
            traceparent text
        );
    """)
    connection = op.get_bind().connection.driver_connection
    database = sql.Identifier(connection.info.dbname)
    password = sql.Literal(os.environ["SERVICE_DB_PASSWORD"])
    # Semgrep exception, 2026-12-29: these take no parameters, and psycopg.sql quotes both values.
    connection.execute(  # nosemgrep: sqlalchemy-execute-raw-query
        sql.SQL("CREATE ROLE service LOGIN PASSWORD {}").format(password)
    )
    connection.execute(  # nosemgrep: sqlalchemy-execute-raw-query
        sql.SQL("GRANT CONNECT ON DATABASE {} TO service").format(database)
    )
    op.execute("""
        GRANT SELECT, INSERT ON decisions, outbox, alerts TO service;
        GRANT UPDATE (published_at) ON outbox TO service;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE alerts, outbox, decisions;
        DROP OWNED BY service;
        DROP ROLE service;
    """)
