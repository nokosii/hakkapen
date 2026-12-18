"""The V2 Alembic head matches the native AgentScope tables and V2's own models."""
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from agentscope.app.storage._sql._tables import _Base as NativeBase

from hakka_gateway.keys import Base as GatewayBase
from hakka_gateway import tokens  # noqa: F401  (registers the token tables on GatewayBase)
from hakka_service.models import Base as ServiceBase

pytestmark = pytest.mark.integration


def test_migrated_schema_has_no_drift_from_the_models(sync_engine):
    with sync_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={
            "compare_type": True, "version_table": "hakkagpt_v2_alembic_version"})
        for base in (NativeBase, ServiceBase, GatewayBase):
            diff = compare_metadata(context, base.metadata)
            # Each base sees the others' tables as extra; only differences in its own count.
            own = set(base.metadata.tables)
            drift = [change for change in diff
                     if not (change[0] == "remove_table" and change[1].name not in own)
                     and not (change[0] == "remove_index" and change[1].table.name not in own)]
            assert drift == [], (base.__module__, drift)
