"""The voice worker on a disposable stack: LiveKit, PostgreSQL, Redis, the Agent Service and the gateway.

scripts/voice-integration.sh starts LiveKit, PostgreSQL and Redis, migrates,
and exports their addresses; without them these tests fail rather than skip.
Here the Agent Service (scripted model: each reply is `回覆：<text>`), the
gateway and, where a test needs it, the real voice worker run as their own
processes. No speech is recognised or synthesised: the worker gets dummy
recognition and speech settings, and language identification is switched off.
"""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from urllib.parse import urlsplit, urlunsplit

pytestmark = pytest.mark.integration

VOICE_ROOT = Path(__file__).resolve().parents[2]
SERVICE_ROOT = VOICE_ROOT.parent / "service"
SERVICE_TOKEN = "voice-integration-service-token-0123456789"  # gitleaks:allow (fake test value)
REQUIRED = ("HAKKAGPT_V2_TEST_DATABASE_URL", "HAKKAGPT_V2_TEST_REDIS_URL", "TEST_LIVEKIT_URL",
            "TEST_LIVEKIT_API_KEY", "TEST_LIVEKIT_API_SECRET")
INTEGRATION_DIR = Path(__file__).parent


def pytest_collection_modifyitems(items):
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def service_command(*args) -> list[str]:
    """Run in the Service's own project (its own lock), from service/."""
    return ["uv", "run", "--quiet", "--locked", "--project", str(SERVICE_ROOT), "python", *args]


@dataclass
class Stack:
    database_url: str
    redis_url: str
    livekit_url: str
    livekit_key: str
    livekit_secret: str
    service_url: str = ""
    gateway_url: str = ""
    logs: Path | None = None

    def environment(self) -> dict:
        return {
            "PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"),
            "HAKKAGPT_INTERNAL_SERVICE_TOKEN": SERVICE_TOKEN,
            "HAKKAGPT_GATEWAY_DATABASE_URL": self.database_url,
        }

    def cli(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(service_command("-m", "hakka_gateway.cli", *args), cwd=SERVICE_ROOT,
                              env=self.environment(), capture_output=True, text=True, timeout=120, check=True)

    def issue_key(self) -> tuple[str, str]:
        done = self.cli("issue", "--name", f"voice-it-{uuid4().hex[:6]}")
        return done.stderr.strip().removeprefix("key_id: "), done.stdout.strip()

    def revoke_key(self, key_id: str) -> None:
        self.cli("revoke", key_id)

    def client(self, key: str, user_id: str | None = None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {key}"}
        if user_id is not None:
            headers["X-User-ID"] = user_id
        return httpx.AsyncClient(base_url=self.gateway_url, headers=headers, timeout=30)

    @contextmanager
    def worker(self):
        """The real voice worker (hakka_voice.agent start), registered with the disposable LiveKit."""
        log = self.logs / f"worker-{uuid4().hex[:6]}.log"
        environment = {
            **self.environment(),
            "LIVEKIT_URL": self.livekit_url, "LIVEKIT_API_KEY": self.livekit_key,
            "LIVEKIT_API_SECRET": self.livekit_secret,
            "HAKKAGPT_VOICE_AGENT_SERVICE_URL": self.service_url, "HAKKAGPT_VOICE_HEALTH_PORT": "0",
            # Never reached in these tests; a real key never enters them.
            "XAI_API_KEY": "voice-integration-no-network", "GOHAKKA_ASR_URL": "http://127.0.0.1:9",
            "GOHAKKA_ASR_TOKEN": "voice-integration-no-network",
            # No language models on a test stack: `auto` is taken as Mandarin here.
            "HAKKAGPT_VOICE_LANGUAGE_ID_DISABLED": "true",
        }
        with open(log, "wb") as output:
            process = subprocess.Popen([sys.executable, "-m", "hakka_voice.agent", "start", "--log-level", "INFO"],
                                       cwd=VOICE_ROOT, env=environment, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 60
            while b"registered worker" not in log.read_bytes():
                assert process.poll() is None, log.read_text(errors="replace")[-4000:]
                assert time.monotonic() < deadline, "the voice worker did not register"
                time.sleep(0.2)
            yield log
        finally:
            stop(process)


def stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def wait_healthy(url: str, process: subprocess.Popen, log: Path, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while True:
        assert process.poll() is None, log.read_text(errors="replace")[-4000:]
        try:
            if httpx.get(url, timeout=2).json().get("status") == "ok":
                return
        except (httpx.HTTPError, ValueError):
            pass
        assert time.monotonic() < deadline, f"{url} did not become healthy"
        time.sleep(0.2)


@pytest.fixture(scope="session")
def stack():
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        pytest.fail("disposable voice stack not provisioned (run scripts/voice-integration.sh); missing "
                    + ", ".join(missing))
    url = urlsplit(os.environ["HAKKAGPT_V2_TEST_DATABASE_URL"])
    assert url.hostname == "127.0.0.1" and url.path.endswith("_test"), "not a disposable test database"
    livekit = os.environ["TEST_LIVEKIT_URL"]
    assert livekit.startswith("ws://127.0.0.1:"), "not a disposable LiveKit"
    stack = Stack(database_url=urlunsplit(url._replace(scheme="postgresql+asyncpg")),
                  redis_url=os.environ["HAKKAGPT_V2_TEST_REDIS_URL"], livekit_url=livekit,
                  livekit_key=os.environ["TEST_LIVEKIT_API_KEY"], livekit_secret=os.environ["TEST_LIVEKIT_API_SECRET"])
    service_port, gateway_port = free_port(), free_port()
    stack.service_url, stack.gateway_url = f"http://127.0.0.1:{service_port}", f"http://127.0.0.1:{gateway_port}"
    # VOICE_IT_LOG_DIR keeps the processes' logs there for a failed run; else they go with the run.
    keep = os.environ.get("VOICE_IT_LOG_DIR")
    with tempfile.TemporaryDirectory(prefix="hakkagpt-v2-voice-it-", dir=keep, delete=keep is None) as scratch:
        stack.logs = Path(scratch)
        environment = {
            **stack.environment(),
            "HAKKAGPT_SERVICE_DATABASE_URL": stack.database_url, "HAKKAGPT_SERVICE_REDIS_URL": stack.redis_url,
            "HAKKAGPT_SERVICE_WORKSPACE_DIR": scratch,
            "HAKKAGPT_SERVICE_OPENROUTER_API_KEY": "integration-no-network",
            "HAKKAGPT_SERVICE_OPENROUTER_BASE_URL": "http://127.0.0.1:9/v1",
            "HAKKAGPT_GATEWAY_AGENT_SERVICE_URL": stack.service_url,
            "HAKKAGPT_GATEWAY_LIVEKIT_URL": livekit.replace("ws://", "http://"),
            "HAKKAGPT_GATEWAY_LIVEKIT_PUBLIC_URL": livekit,
            "HAKKAGPT_GATEWAY_LIVEKIT_API_KEY": stack.livekit_key,
            "HAKKAGPT_GATEWAY_LIVEKIT_API_SECRET": stack.livekit_secret,
        }
        started = []
        try:
            for name, args, port in (
                    ("service", ("-m", "tests.integration.service_process", "--port", str(service_port)),
                     service_port),
                    ("gateway", ("-m", "hakka_gateway", "--port", str(gateway_port)), gateway_port)):
                log = stack.logs / f"{name}.log"
                with open(log, "wb") as output:
                    process = subprocess.Popen(service_command(*args), cwd=SERVICE_ROOT, env=environment,
                                               stdout=output, stderr=subprocess.STDOUT)
                started.append(process)
                wait_healthy(f"http://127.0.0.1:{port}/health", process, log)
            yield stack
        finally:
            for process in reversed(started):
                stop(process)


@pytest.fixture(scope="session")
def worker(stack):
    with stack.worker() as log:
        yield log


@pytest.fixture
def user(stack):
    """A fresh API key and user for one test."""
    key_id, key = stack.issue_key()
    return key_id, key, f"voice-user-{uuid4().hex[:8]}"


async def eventually(check, timeout: float = 15, interval: float = 0.1):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = await check() if asyncio.iscoroutinefunction(check) else check()
        if value:
            return value
        assert asyncio.get_running_loop().time() < deadline, "condition not reached in time"
        await asyncio.sleep(interval)
