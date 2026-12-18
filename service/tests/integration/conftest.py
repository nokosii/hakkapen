"""Disposable PostgreSQL and Redis for the gateway HTTP seam; never a shared database.

scripts/integration.sh (make v2-integration) starts compose.integration.yml,
migrates the database and exports the two URLs below. Without them these tests
fail rather than skip, so a run without the stack never counts as passing.
"""
import os
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from hakka_gateway.app import create_gateway_app
from hakka_gateway.keys import KeyStore
from hakka_gateway.settings import GatewaySettings
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

from .scripted_gohakka import ScriptedGohakka
from .scripted_model import Gates, ScriptedModel

pytestmark = pytest.mark.integration

SERVICE_TOKEN = "integration-service-token-0123456789abcdef"  # gitleaks:allow (fake test value)
REQUIRED = ("HAKKAGPT_V2_TEST_DATABASE_URL", "HAKKAGPT_V2_TEST_REDIS_URL")


def _require_stack():
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        pytest.fail("disposable V2 stack not provisioned (run make v2-integration); missing " + ", ".join(missing))
    url = make_url(os.environ["HAKKAGPT_V2_TEST_DATABASE_URL"])
    # Refuse anything that is not a loopback test database.
    assert url.host == "127.0.0.1" and url.database.endswith("_test"), "not a disposable test database"
    return url.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False), \
        os.environ["HAKKAGPT_V2_TEST_REDIS_URL"]


@pytest.fixture
def stack_urls():
    return _require_stack()


@pytest.fixture
def sync_engine(stack_urls):
    engine = create_engine(make_url(stack_urls[0]).set(drivername="postgresql+psycopg"))
    yield engine
    engine.dispose()


@pytest.fixture
def api_key(stack_urls):
    store = KeyStore(stack_urls[0])
    try:
        yield store.issue("integration")
    finally:
        store.close()


class TitleModel:
    """Answers each title request with the next scripted title; an exception is raised instead."""

    def __init__(self, answers=("客語問候",)):
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@dataclass
class Stack:
    """Agent Service and gateway in this process, connected by ASGI, on the real stack."""
    database_url: str
    redis_url: str
    workspace: str
    model_log: list = field(default_factory=list)
    gates: Gates = field(default_factory=Gates)
    titles: TitleModel = field(default_factory=TitleModel)
    # Model calls whose user text is a key here wait until the event is set.
    holds: dict = field(default_factory=dict)
    # gohakka Pro, scripted (Hakka voice replies, #13).
    gohakka: ScriptedGohakka = field(default_factory=ScriptedGohakka)

    @asynccontextmanager
    async def running(self, probe_transport: httpx.AsyncBaseTransport | None = None, **gateway_settings):
        """Run both apps; ``gateway_settings`` override the gateway's settings.

        ``probe_transport`` answers the gateway's health probes of LiveKit and the voice worker."""
        log, gates, holds = self.model_log, self.gates, self.holds

        async def scripted(_user_id, _agent_id, session_id, *_args):
            # A session named in `gates.preparing` holds its next run while the
            # run is still being assembled, before the model or any saving.
            if (gate := gates.preparing.pop(session_id, None)) is not None:
                gates.reached[gate].set()
                await gates.release[gate].wait()
            return [ScriptedModel(log, gates, holds)]

        service = create_service_app(ServiceSettings(
            database_url=self.database_url, redis_url=self.redis_url,
            HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN, workspace_dir=self.workspace,
            # The native model is built but never reached: no network in tests.
            openrouter_api_key="integration-no-network", openrouter_base_url="http://127.0.0.1:9/v1",
        ), extra_middlewares=scripted, title_model=self.titles, translate_transport=self.gohakka.transport())
        gateway = create_gateway_app(
            GatewaySettings(database_url=self.database_url, HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN,
                            **gateway_settings),
            service_transport=httpx.ASGITransport(app=service), probe_transport=probe_transport)
        async with service.router.lifespan_context(service), gateway.router.lifespan_context(gateway):
            yield RunningStack(service, gateway)


@dataclass
class RunningStack:
    service: object
    gateway: object

    def client(self, key: str | None = None, user_id: str | None = None) -> httpx.AsyncClient:
        headers = {}
        if key is not None:
            headers["Authorization"] = f"Bearer {key}"
        if user_id is not None:
            headers["X-User-ID"] = user_id
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.gateway),
                                 base_url="http://gateway.test", headers=headers, timeout=30)

    def service_client(self, headers=None) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.service),
                                 base_url="http://service.test", headers=headers or {}, timeout=30)


@pytest.fixture
def stack(stack_urls):
    with tempfile.TemporaryDirectory(prefix="hakkagpt-v2-workspaces-") as workspace:
        yield Stack(*stack_urls, workspace)


@pytest.fixture
async def running(stack):
    async with stack.running() as running:
        yield running


@pytest.fixture
async def redis(stack_urls):
    client = Redis.from_url(stack_urls[1])
    yield client
    await client.aclose()
