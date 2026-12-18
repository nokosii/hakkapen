"""Hakka voice (#13): a Hakka utterance's dialect and the reply units of Hakka voice turns.

`coordinator_voice_inputs.dialect` is the session dialect a Hakka final was
recognised in; the turn is translated and spoken in it. `hakka_reply_units`
keeps each translated unit of a Hakka voice turn's reply (ADR-0017): the
Mandarin the assistant wrote, what was shown and spoken, and whether that unit
fell back to Mandarin.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0005_hakka_voice"
down_revision = "v2_0004_voice_inputs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("coordinator_voice_inputs", sa.Column("dialect", sa.String(), nullable=True))
    op.create_table(
        "hakka_reply_units",
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("unit_index", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("reply_id", sa.String(), nullable=False),
        sa.Column("language", sa.String(), nullable=False),
        sa.Column("dialect", sa.String(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("display", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["coordinator_requests.request_id"]),
        sa.PrimaryKeyConstraint("request_id", "unit_index"),
    )
    op.create_index("ix_hakka_reply_units_session_id", "hakka_reply_units", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_hakka_reply_units_session_id", table_name="hakka_reply_units")
    op.drop_table("hakka_reply_units")
    op.drop_column("coordinator_voice_inputs", "dialect")
