"""Versioned policies, mule risk per account, and everything a decision needs to be replayed."""

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

POLICY = Path(__file__).parents[1] / "policies" / "1.json"


def upgrade() -> None:
    op.execute("""
        -- A stored policy never changes. A change, or a rollback, is a new version.
        CREATE TABLE policies (
            version integer PRIMARY KEY CHECK (version > 0),
            document jsonb NOT NULL,
            effective_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );

        -- Filled by the graph worker (Phase 5) and by confirmed cases (Phase 7).
        CREATE TABLE mule_risks (
            account_token text PRIMARY KEY,
            band text NOT NULL CHECK (band IN ('low', 'medium', 'high', 'confirmed')),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        GRANT SELECT ON policies, mule_risks TO service;

        ALTER TABLE decisions
            ADD initiated_at timestamptz,
            ADD policy_version integer REFERENCES policies,
            ADD feature_version integer,
            ADD mule_band text NOT NULL DEFAULT 'unknown',
            ADD mule_updated_at timestamptz,
            ADD degraded boolean NOT NULL DEFAULT false,
            ALTER rule_version DROP NOT NULL,
            DROP CONSTRAINT decisions_action_check,
            ADD CONSTRAINT decisions_action_check
                CHECK (action IN ('ALLOW', 'WARN', 'HOLD', 'BLOCK'));
        UPDATE decisions SET initiated_at = created_at;
        ALTER TABLE decisions
            ALTER initiated_at SET NOT NULL,
            -- Phase 1 decisions name fixed rules in code, later ones a stored policy.
            ADD CHECK (num_nonnulls(rule_version, policy_version) = 1);

        -- The history worker writes the latest decisions again when it starts.
        CREATE INDEX decisions_created ON decisions (created_at);
        DROP INDEX decisions_payee;
    """)
    op.get_bind().execute(
        sa.text("INSERT INTO policies VALUES (1, CAST(:document AS jsonb), now())"),
        {"document": json.dumps(json.loads(POLICY.read_text(encoding="utf-8")))},
    )


def downgrade() -> None:
    """Only works while no payment was blocked, because Phase 1 had no such action."""
    op.execute("""
        UPDATE decisions SET rule_version = 'policy-' || policy_version, policy_version = NULL
            WHERE policy_version IS NOT NULL;
        ALTER TABLE decisions
            DROP initiated_at, DROP policy_version, DROP feature_version, DROP mule_band,
            DROP mule_updated_at, DROP degraded,
            ALTER rule_version SET NOT NULL,
            DROP CONSTRAINT decisions_action_check,
            ADD CONSTRAINT decisions_action_check CHECK (action IN ('ALLOW', 'WARN', 'HOLD'));
        DROP INDEX decisions_created;
        CREATE INDEX decisions_payee ON decisions (sender_token, receiver_token);
        DROP TABLE mule_risks, policies;
    """)
