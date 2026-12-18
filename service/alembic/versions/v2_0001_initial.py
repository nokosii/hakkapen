"""V2 initial schema: native AgentScope tables, the Coordinator and the gateway's API keys.

The native tables are a frozen snapshot of AgentScope 2.0.8+morari.1
(upstream c7d8e31bfd0a2f85e67b6235bd44c09fce259106, storage/_sql/_tables.py,
Apache-2.0), copied from Morari agent/alembic/versions/as_0001_initial.py.
This revision never imports live models. The Coordinator tables follow Morari's
head schema without voice, background, trigger and timing tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "v2_0001"
down_revision = None
branch_labels = None
depends_on = None

NATIVE_TABLES = ("knowledge_documents", "teams", "skills", "sessions", "schedules", "messages", "mcps",
                 "knowledge_bases", "credentials", "channels", "agents")


def upgrade() -> None:
    # --- native AgentScope 2.0.8+morari.1 ---
    op.create_table(
        "agents",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_agents_created_at"), "agents", ["created_at"], unique=False
    )
    op.create_index(op.f("ix_agents_source"), "agents", ["source"], unique=False)
    op.create_index(
        op.f("ix_agents_updated_at"), "agents", ["updated_at"], unique=False
    )
    op.create_index(op.f("ix_agents_user_id"), "agents", ["user_id"], unique=False)
    op.create_index(
        "ix_agents_user_source", "agents", ["user_id", "source"], unique=False
    )
    op.create_table(
        "channels",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("platform_bot_id", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("platform_bot_id", name="uq_channels_bot"),
    )
    op.create_index(
        op.f("ix_channels_created_at"), "channels", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_channels_updated_at"), "channels", ["updated_at"], unique=False
    )
    op.create_index(op.f("ix_channels_user_id"), "channels", ["user_id"], unique=False)
    op.create_table(
        "credentials",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_credentials_created_at"), "credentials", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_credentials_updated_at"), "credentials", ["updated_at"], unique=False
    )
    op.create_index(
        op.f("ix_credentials_user_id"), "credentials", ["user_id"], unique=False
    )
    op.create_table(
        "knowledge_bases",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_knowledge_bases_created_at"),
        "knowledge_bases",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_bases_updated_at"),
        "knowledge_bases",
        ["updated_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_bases_user_id"), "knowledge_bases", ["user_id"], unique=False
    )
    op.create_table(
        "mcps",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_mcps_user_name"),
    )
    op.create_index(op.f("ix_mcps_created_at"), "mcps", ["created_at"], unique=False)
    op.create_index(op.f("ix_mcps_updated_at"), "mcps", ["updated_at"], unique=False)
    op.create_index(op.f("ix_mcps_user_id"), "mcps", ["user_id"], unique=False)
    op.create_table(
        "messages",
        sa.Column("session_id", sa.String(length=255), nullable=False),
        sa.Column("msg_id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "msg_id"),
    )
    op.create_index(
        "ix_messages_session_created",
        "messages",
        ["session_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "schedules",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("agent_id", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_schedules_agent_id"), "schedules", ["agent_id"], unique=False
    )
    op.create_index(
        op.f("ix_schedules_created_at"), "schedules", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_schedules_updated_at"), "schedules", ["updated_at"], unique=False
    )
    op.create_index(
        op.f("ix_schedules_user_id"), "schedules", ["user_id"], unique=False
    )
    op.create_table(
        "sessions",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("agent_id", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_schedule_id", sa.String(length=255), nullable=True),
        sa.Column("team_id", sa.String(length=255), nullable=True),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_sessions_agent_id"), "sessions", ["agent_id"], unique=False
    )
    op.create_index(
        op.f("ix_sessions_created_at"), "sessions", ["created_at"], unique=False
    )
    op.create_index(op.f("ix_sessions_source"), "sessions", ["source"], unique=False)
    op.create_index(
        op.f("ix_sessions_source_schedule_id"),
        "sessions",
        ["source_schedule_id"],
        unique=False,
    )
    op.create_index(op.f("ix_sessions_team_id"), "sessions", ["team_id"], unique=False)
    op.create_index(
        op.f("ix_sessions_updated_at"), "sessions", ["updated_at"], unique=False
    )
    op.create_index(
        "ix_sessions_user_agent", "sessions", ["user_id", "agent_id"], unique=False
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)
    op.create_table(
        "skills",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_skills_user_name"),
    )
    op.create_index(
        op.f("ix_skills_created_at"), "skills", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_skills_updated_at"), "skills", ["updated_at"], unique=False
    )
    op.create_index(op.f("ix_skills_user_id"), "skills", ["user_id"], unique=False)
    op.create_table(
        "teams",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("session_id", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_teams_created_at"), "teams", ["created_at"], unique=False)
    op.create_index(op.f("ix_teams_updated_at"), "teams", ["updated_at"], unique=False)
    op.create_index(op.f("ix_teams_user_id"), "teams", ["user_id"], unique=False)
    op.create_table(
        "knowledge_documents",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=255), nullable=False),
        sa.Column("processing_node", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"], ["knowledge_bases.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_kd_status_lease",
        "knowledge_documents",
        ["status", "lease_expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_kd_user_kb",
        "knowledge_documents",
        ["user_id", "knowledge_base_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_created_at"),
        "knowledge_documents",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_knowledge_base_id"),
        "knowledge_documents",
        ["knowledge_base_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_status"),
        "knowledge_documents",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_updated_at"),
        "knowledge_documents",
        ["updated_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_user_id"),
        "knowledge_documents",
        ["user_id"],
        unique=False,
    )
    # --- Coordinator (Morari agent/service/models.py, text input only) ---
    op.create_table(
        "coordinator_session_cursors",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("next_accepted_seq", sa.Integer(), nullable=False),
        sa.Column("active_run_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "agent_id", "session_id"),
    )
    op.create_table(
        "coordinator_requests",
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("accepted_seq", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("promoted", sa.Boolean(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("request_id"),
        sa.UniqueConstraint("user_id", "agent_id", "session_id", "accepted_seq"),
    )
    op.create_table(
        "coordinator_runs",
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("owner_epoch", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("persisted", sa.Boolean(), nullable=False),
        sa.Column("owner_stopped", sa.Boolean(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=True),
        sa.Column("failure_reason", sa.JSON(), nullable=True),
        sa.Column("state_changed_at", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["coordinator_requests.request_id"]),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_table(
        "coordinator_commands",
        sa.Column("command_id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("coalesced_to", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["coordinator_requests.request_id"]),
        sa.ForeignKeyConstraint(["run_id"], ["coordinator_runs.run_id"]),
        sa.PrimaryKeyConstraint("command_id"),
    )
    op.create_table(
        "hakka_text_receipts",
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["coordinator_requests.request_id"]),
        sa.PrimaryKeyConstraint("request_id"),
    )
    op.create_table(
        "hakka_session_tombstones",
        sa.Column("session_id", sa.String(length=255), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("session_id"),
    )

    # --- gateway API keys (hakka_gateway/keys.py); only the SHA-256 of each key ---
    op.create_table(
        "gateway_api_keys",
        sa.Column("key_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key_id"),
        sa.UniqueConstraint("key_hash"),
    )


def downgrade() -> None:
    for table in ("gateway_api_keys", "hakka_session_tombstones", "hakka_text_receipts", "coordinator_commands",
                  "coordinator_runs", "coordinator_requests", "coordinator_session_cursors", *NATIVE_TABLES):
        op.drop_table(table)
