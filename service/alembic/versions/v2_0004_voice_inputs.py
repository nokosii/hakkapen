"""Voice utterances for the Coordinator (#12): coordinator_voice_inputs.

A voice request is accepted at speech start (state `waiting_input`) and gets
its text with the final transcript; this table keeps the utterance's stop
intent, deadline, failure and spoken language.

It follows #16's v2_0003_admin_keys, the head on main when #12 was merged;
it touches no table the earlier revisions add.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0004_voice_inputs"
down_revision = "v2_0003_admin_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coordinator_voice_inputs",
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("command_id", sa.String(), nullable=False),
        sa.Column("expected_run_id", sa.String(), nullable=True),
        sa.Column("deadline", sa.Float(), nullable=True),
        sa.Column("failure", sa.String(), nullable=True),
        sa.Column("language", sa.String(), nullable=True),
        sa.Column("language_source", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["coordinator_requests.request_id"]),
        sa.PrimaryKeyConstraint("request_id"),
        sa.UniqueConstraint("command_id"),
    )


def downgrade() -> None:
    op.drop_table("coordinator_voice_inputs")
