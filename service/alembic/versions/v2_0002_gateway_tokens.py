"""Gateway short-lived user tokens and user revocations (hakka_gateway/tokens.py, #11).

Only the SHA-256 of each token is stored. A user's revocation row holds the
latest "revoke user" time; tokens issued at or before it are dead.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0002_gateway_tokens"
down_revision = "v2_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gateway_user_tokens",
        sa.Column("token_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("key_id", sa.String(length=36), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["key_id"], ["gateway_api_keys.key_id"]),
        sa.PrimaryKeyConstraint("token_id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_gateway_user_tokens_expires_at", "gateway_user_tokens", ["expires_at"])
    op.create_table(
        "gateway_user_revocations",
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index("ix_gateway_user_revocations_revoked_at", "gateway_user_revocations", ["revoked_at"])
    # The revocation feed (hakka_gateway/revocation.py) reads keys revoked since a time.
    op.create_index("ix_gateway_api_keys_revoked_at", "gateway_api_keys", ["revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_gateway_api_keys_revoked_at", table_name="gateway_api_keys")
    op.drop_table("gateway_user_revocations")
    op.drop_table("gateway_user_tokens")
