"""The Coordinator's numbers and order: a text budget of 5, voice's own budget, voice first, one run at a time."""
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url

from hakka_service.coordinator import Coordinator, NotPromotable, PendingInputLimit
from hakka_service.identity import leader_id_for_user
from hakka_service.settings import ServiceSettings

pytestmark = pytest.mark.integration


@pytest.fixture
def coordinator(stack_urls):
    core = Coordinator(make_url(stack_urls[0]).set(drivername="postgresql+psycopg").render_as_string(
        hide_password=False), threads=1)
    yield core
    core.close()


def test_the_default_pending_limit_is_five(stack_urls):
    assert ServiceSettings(database_url=stack_urls[0], redis_url=stack_urls[1]).pending_input_limit == 5


def test_voice_has_its_own_budget_and_dispatch_is_voice_then_promoted_then_text_then_background(coordinator):
    user_id = f"user-{uuid4().hex[:8]}"
    source = dict(user_id=user_id, agent_id=leader_id_for_user(user_id), session_id=str(uuid4()))

    def submit(origin, label, limit=5):
        request_id = str(uuid4())
        coordinator.submit(**source, request_id=request_id, text=label, origin=origin, pending_limit=limit)
        return request_id

    running = submit("text", "running")
    active = coordinator.allocate_next(**source, owner_epoch=1)
    texts = [submit("text", f"text {n}") for n in range(5)]
    with pytest.raises(PendingInputLimit):
        submit("text", "sixth text")
    # A full text queue does not block speech.
    voice = submit("voice", "voice")
    background = submit("background", "background", limit=None)
    # Only one run at a time: nothing else is allocated while one is active.
    assert coordinator.allocate_next(**source, owner_epoch=1) is None
    assert coordinator.promote(**source, request_id=texts[3], command_id=str(uuid4()),
                               expected_run_id=active.run_id) == "accepted"

    order = [active.request_id]
    coordinator.settle_restart_run(active.run_id)
    while (allocation := coordinator.allocate_next(**source, owner_epoch=1)) is not None:
        order.append(allocation.request_id)
        assert coordinator.allocate_next(**source, owner_epoch=1) is None
        coordinator.settle_restart_run(allocation.run_id)

    assert order == [running, voice, texts[3], texts[0], texts[1], texts[2], texts[4], background]


def test_the_voice_budget_counts_only_voice(coordinator):
    user_id = f"user-{uuid4().hex[:8]}"
    source = dict(user_id=user_id, agent_id=leader_id_for_user(user_id), session_id=str(uuid4()))
    coordinator.submit(**source, request_id=str(uuid4()), text="running", origin="text", pending_limit=5)
    coordinator.allocate_next(**source, owner_epoch=1)
    for n in range(5):
        coordinator.submit(**source, request_id=str(uuid4()), text=f"voice {n}", origin="voice", pending_limit=5)
    with pytest.raises(PendingInputLimit):
        coordinator.submit(**source, request_id=str(uuid4()), text="sixth voice", origin="voice", pending_limit=5)
    # Text counts every queued input, so queued speech also fills the text budget.
    with pytest.raises(PendingInputLimit):
        coordinator.submit(**source, request_id=str(uuid4()), text="text", origin="text", pending_limit=5)


def test_only_text_can_be_promoted(coordinator):
    user_id = f"user-{uuid4().hex[:8]}"
    source = dict(user_id=user_id, agent_id=leader_id_for_user(user_id), session_id=str(uuid4()))
    voice = str(uuid4())
    coordinator.submit(**source, request_id=voice, text="voice", origin="voice")
    with pytest.raises(NotPromotable):
        coordinator.promote(**source, request_id=voice, command_id=str(uuid4()), expected_run_id=None)
