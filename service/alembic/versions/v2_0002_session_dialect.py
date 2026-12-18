"""Per-session assistant settings: the Hakka dialect (#10).

Follows #11's gateway tokens revision, which merged first.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0002_session_dialect"
down_revision = "v2_0002_gateway_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hakka_session_settings",
        sa.Column("session_id", sa.String(length=255), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("dialect", sa.String(length=16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("session_id"),
    )


def downgrade() -> None:
    op.drop_table("hakka_session_settings")
