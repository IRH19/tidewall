"""The scam model: policy version 2 names it, and each decision keeps its probability."""

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"

POLICY = Path(__file__).parents[1] / "policies" / "2.json"


def upgrade() -> None:
    op.execute("""
        -- Both are empty when the rules decided alone.
        ALTER TABLE decisions
            ADD model_version integer,
            ADD scam_probability double precision CHECK (scam_probability BETWEEN 0 AND 1),
            ADD CHECK (num_nonnulls(model_version, scam_probability) <> 1);
    """)
    op.get_bind().execute(
        sa.text("INSERT INTO policies VALUES (2, CAST(:document AS jsonb), now())"),
        {"document": json.dumps(json.loads(POLICY.read_text(encoding="utf-8")))},
    )


def downgrade() -> None:
    """Earlier code cannot read a policy with a model, so its decisions keep only the name."""
    op.execute("""
        UPDATE decisions SET rule_version = 'policy-' || policy_version, policy_version = NULL
            WHERE policy_version > 1;
        DELETE FROM policies WHERE version > 1;
        ALTER TABLE decisions DROP model_version, DROP scam_probability;
    """)
