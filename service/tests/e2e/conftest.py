"""Real external services with real keys; nothing replaced (make v2-e2e).

Keys come only from the explicit env file named by HAKKAGPT_V2_E2E_ENV_FILE
(ADR-0006). A missing key fails the test that needs it, so an unconfigured
run never counts as passing; Serpent has no key in any environment yet and is
reported as skipped with that reason.
"""
import os

import pytest

from hakka_common.envfile import load_env_file

from ..integration.conftest import api_key, stack_urls, sync_engine  # noqa: F401 - shared fixtures

load_env_file(os.environ.get("HAKKAGPT_V2_E2E_ENV_FILE"))


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.e2e)


def require(*names: str) -> dict[str, str]:
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        pytest.fail("real-service key not configured: " + ", ".join(missing))
    return {name: os.environ[name] for name in names}
