"""Administrator API keys (#16): a flag on gateway_api_keys.

Only an administrator key may call the read-only console reads under
`/api/v2/admin` (Spec #7 V2-ADMIN). Existing keys stay ordinary keys.

It follows v2_0002_session_dialect, the head on main when #16 was merged.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0003_admin_keys"
down_revision = "v2_0002_session_dialect"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("gateway_api_keys",
                  sa.Column("admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("gateway_api_keys", "admin")
