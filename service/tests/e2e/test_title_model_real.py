"""The title model against the real OpenRouter model; nothing replaced.

Run with a real key: `HAKKAGPT_SERVICE_OPENROUTER_API_KEY=... uv run --locked pytest tests/e2e -m e2e`.
Without the key this test fails rather than skips, so a run without it never counts as passing.
"""
import os

import pytest

from hakka_service.settings import ServiceSettings
from hakka_service.titles import OpenRouterTitleModel, build_title_prompt, normalize_title

pytestmark = pytest.mark.e2e


@pytest.fixture
def model():
    if not os.environ.get("HAKKAGPT_SERVICE_OPENROUTER_API_KEY"):
        pytest.fail("HAKKAGPT_SERVICE_OPENROUTER_API_KEY is required for the real title model test")
    return OpenRouterTitleModel(ServiceSettings(database_url="postgresql+asyncpg://unused/none",
                                                redis_url="redis://unused"))


@pytest.mark.parametrize("message", ["「你好」客語怎麼講？", "How do I say thank you in Hakka?"])
async def test_the_real_model_titles_a_first_message_within_v1_rules(model, message):
    title = normalize_title(await model.generate(build_title_prompt(message)))
    assert title is not None


async def test_a_message_with_nothing_to_title_still_gets_a_valid_title_or_none(model):
    # "No data" case: a message with no topic. Any answer must still pass V1's rules or be refused.
    raw = await model.generate(build_title_prompt("嗯"))
    title = normalize_title(raw)
    assert title is None or len(title) <= 16
