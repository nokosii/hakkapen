"""Hakka voice replies (#13, #31) against the real gohakka Pro: per-unit translation in each dialect.

gohakka-kit's HakkaReply on hakkaGPT's translator. Request budget per run: gohakka Pro 6. The spoken Hakka is exactly what the
translation service returned (ADR-0007): each unit's text is compared with a
direct call's result for the same text, dialect and engine.
"""
import httpx
from agentscope.event import TextBlockDeltaEvent

from gohakka_kit.core.translation import TranslationHealth, engine_by_length as translation_engine
from gohakka_kit.service.hakka_reply import HakkaReply

from hakka_service.translation import HakkaTranslator

from .conftest import require

GOHAKKA_URL = "https://api.gohakka.org/v3/pro/text/translations"


def translator(timeout=30, transport=None):
    return HakkaTranslator(api_key=require("GOHAKKA_PRO_API_KEY")["GOHAKKA_PRO_API_KEY"], url=GOHAKKA_URL,
                           timeout=timeout, transport=transport)


class Recorded(httpx.AsyncBaseTransport):
    """The real network, with every answer's Hakka kept for comparison."""

    def __init__(self):
        self.inner, self.hakka = httpx.AsyncHTTPTransport(), []

    async def handle_async_request(self, request):
        response = await self.inner.handle_async_request(request)
        await response.aread()
        self.hakka.append("".join(response.json()["data"]["hak"]))
        return response


async def test_each_unit_is_the_services_own_hakka_in_the_turns_dialect():
    # Two units: the first by the model engine (11-50 characters), the second by the dictionary.
    first, second = "今天天氣很好，我們一起去公園散步吧。", "謝謝你。"
    assert (translation_engine(first), translation_engine(second)) == ("model", "dict")
    recorded, saved = Recorded(), []

    async def save(row):
        saved.append(row)
    reply = HakkaReply(translator(transport=recorded), "hailu", save, TranslationHealth())
    wire = [event async for event in reply.wire(TextBlockDeltaEvent(reply_id="m", block_id="b",
                                                                      delta=first + second))]
    wire += [event async for event in reply.flush()]
    units = [event["unit"] | {"text": event["delta"]} for event in wire if event["type"] == "TEXT_BLOCK_DELTA"]
    assert [(unit["language"], unit["dialect"]) for unit in units] == [("hak", "hailu"), ("hak", "hailu")]
    # What is shown and spoken is exactly what gohakka Pro answered, character for character.
    assert [unit["text"] for unit in units] == recorded.hakka
    assert all(unit["text"] and unit["text"] != source for unit, source in zip(units, (first, second)))
    assert [row["source"] for row in saved] == [first, second]


async def test_a_unit_translates_in_both_dialects():
    text = "我吃飽了，你呢？"
    sixian, hailu = [await translator().translate_unit(text, dialect) for dialect in ("sixian", "hailu")]
    assert sixian.strip() and hailu.strip() and text not in (sixian, hailu)


async def test_a_marked_span_is_never_sent_and_is_spoken_as_written():
    # Morari-work#336: only the unmarked text reaches gohakka Pro; the span and no marks are shown.
    recorded, answers = Recorded(), {}

    class Seen(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            text = (await request.aread()).decode().split('name="text"\r\n\r\n', 1)[1].split("\r\n", 1)[0]
            response = await recorded.handle_async_request(request)
            answers[text] = "".join(response.json()["data"]["hak"])
            return response

    async def save(_row):
        pass
    reply = HakkaReply(translator(transport=Seen()), "sixian", save, TranslationHealth())
    source = "客語的⟦做得無⟧，就是可以嗎的意思。"
    wire = [event async for event in reply.wire(TextBlockDeltaEvent(reply_id="m", block_id="b", delta=source))]
    wire += [event async for event in reply.flush()]
    shown = "".join(event["delta"] for event in wire if event["type"] == "TEXT_BLOCK_DELTA")
    assert sorted(answers) == sorted(["客語的", "，就是可以嗎的意思。"])
    assert "⟦" not in shown and "⟧" not in shown
    assert shown == answers["客語的"] + "做得無" + answers["，就是可以嗎的意思。"]
