"""Hakka voice replies (#13, ADR-0017) in hakkaGPT's wiring: stored units in history, the text middleware.

Unit cutting, translation, Mandarin fallback and verbatim marks themselves are
gohakka-kit's and tested there (#31). Here: history lists hakkaGPT's stored
units with their label, and the text middleware keeps the native events
(marks included) while no output carries a mark (Morari-work#336, ADR-0020).
"""
import json
from types import SimpleNamespace

from agentscope.app._execution import RunRef, current_run
from agentscope.event import TextBlockDeltaEvent, TextBlockEndEvent
from agentscope.message import AssistantMsg
from gohakka_kit.core.reply_units import MANDARIN_LABEL
from gohakka_kit.core.translation import UnitTranslationFailed
from gohakka_kit.service.hakka_reply import HakkaReply
from voice_agent_kit.service.database_threads import DatabaseThreads
from voice_agent_kit.service.streaming import LiveReplay

from hakka_service.hakka_reply import present_hakka_history
from hakka_service.models import ReplyUnitRow
from hakka_service.text import TextMiddleware


# --- history --------------------------------------------------------------------------

def test_history_shows_the_units_and_lists_them_with_the_mandarin_label():
    rows = [ReplyUnitRow(unit_index=0, reply_id="msg-1", language="hak", dialect="sixian", source="第一句。",
                         display="客：第一句。"),
            ReplyUnitRow(unit_index=1, reply_id="msg-1", language="zh", dialect="sixian", source="第二句。",
                         display="第二句。")]
    message = {"id": "msg-1", "role": "assistant",
               "content": [{"type": "text", "text": "第一句。第二句。沒譯到的尾巴"}]}
    shown = present_hakka_history(message, rows)
    assert shown["content"] == [{"type": "text", "text": "客：第一句。第二句。沒譯到的尾巴"}]
    assert shown["units"] == [
        {"index": 0, "language": "hak", "dialect": "sixian", "text": "客：第一句。"},
        {"index": 1, "language": "zh", "dialect": "sixian", "text": "第二句。", "label": MANDARIN_LABEL}]
    assert message["content"][0]["text"] == "第一句。第二句。沒譯到的尾巴"  # stored copy unchanged
    assert present_hakka_history(message, None) is message


def test_history_matches_units_across_text_blocks_split_by_a_tool_call():
    rows = [ReplyUnitRow(unit_index=index, reply_id="msg-1", language="hak", dialect="hailu", source=source,
                         display="客：" + source) for index, source in enumerate(["我查一下。", "查到了。", "就是這樣。"])]
    tool = {"type": "tool_call", "id": "c1", "name": "search_web", "input": "{}"}
    message = {"id": "msg-1", "role": "assistant", "content": [
        {"type": "text", "text": "我查一下。"}, tool, {"type": "text", "text": "查到了。就是這樣。"}]}
    shown = present_hakka_history(message, rows)
    assert shown["content"] == [{"type": "text", "text": "客：我查一下。"}, tool,
                                {"type": "text", "text": "客：查到了。客：就是這樣。"}]
    assert [unit["index"] for unit in shown["units"]] == [0, 1, 2]


def test_history_drops_marks_in_any_turn_and_matches_units_written_with_them():
    plain = {"role": "assistant", "content": [{"type": "text", "text": "就是⟦做得⟧。"}]}
    assert present_hakka_history(plain, None)["content"][0]["text"] == "就是做得。"
    assert "units" not in present_hakka_history(plain, None)
    rows = [ReplyUnitRow(unit_index=0, reply_id="m", language="hak", dialect="sixian",
                         source="客語的⟦做得無⟧。", display="客語个做得無。")]
    hakka = {"role": "assistant", "content": [{"type": "text", "text": "客語的⟦做得無⟧。"}]}
    assert present_hakka_history(hakka, rows)["content"][0]["text"] == "客語个做得無。"


# --- the text middleware ----------------------------------------------------------------

class Translator:
    def __init__(self):
        self.seen = []

    async def translate_unit(self, text, dialect):
        self.seen.append(text)
        if "壞" in text:
            raise UnitTranslationFailed("status", 503)
        return f"客{dialect}:" + text


async def through_middleware(events, hakka=None):
    saved, replay, rows = [], LiveReplay(), []
    transport = SimpleNamespace(begin_replay=lambda _request_id: replay, subscriptions={}, replays={},
                                save_reply=lambda _request_id, reply: saved.append(reply),
                                core=SimpleNamespace(db=DatabaseThreads(1)))

    async def native(**_kwargs):
        for event in events:
            yield event
    token = current_run.set(RunRef("run", "request", 1, "user", "leader", "session"))
    try:
        yielded = [event async for event in TextMiddleware(transport, hakka).on_reply(None, {}, native)]
    finally:
        current_run.reset(token)
        transport.core.db.close()
    wire = [json.loads(frame.decode().split("data: ", 1)[1])["event"] for frame in replay.frames]
    return yielded, wire, saved


def marked_reply():
    return [TextBlockDeltaEvent(reply_id="r", block_id="b", delta="客語講⟦"),
            TextBlockDeltaEvent(reply_id="r", block_id="b", delta="做得"),
            TextBlockDeltaEvent(reply_id="r", block_id="b", delta="⟧。壞了。"),
            TextBlockEndEvent(reply_id="r", block_id="b"), AssistantMsg(name="assistant", content="客語講⟦做得⟧。壞了。")]


async def test_a_turn_that_is_not_hakka_keeps_the_native_marks_but_never_sends_or_saves_them():
    events = marked_reply()
    yielded, wire, saved = await through_middleware(events)
    assert yielded == events  # the native events, and so the assistant's context, keep the marks
    assert [e["delta"] for e in wire if e["type"] == "TEXT_BLOCK_DELTA"] == ["客語講", "做得", "。壞了。"]
    assert saved == ["客語講做得。壞了。"]


async def test_a_hakka_turn_sends_the_span_as_written_and_a_failed_unit_in_mandarin_with_a_notice():
    events, translator, rows = marked_reply(), Translator(), []

    async def save_unit(row):
        rows.append(row)
    yielded, wire, saved = await through_middleware(events, HakkaReply(translator, "hailu", save_unit))
    assert yielded == events
    assert translator.seen == ["客語講", "壞了。"]  # the span and punctuation alone are never sent
    deltas = [(e["delta"], e["unit"]) for e in wire if e["type"] == "TEXT_BLOCK_DELTA"]
    assert deltas == [("客hailu:客語講做得。", {"index": 0, "language": "hak", "dialect": "hailu"}),
                      ("壞了。", {"index": 1, "language": "zh", "dialect": "hailu", "label": MANDARIN_LABEL})]
    assert [e["kind"] for e in wire if e["type"] == "REPLY_NOTICE"] == ["translation_unavailable"]
    assert saved == ["客hailu:客語講做得。壞了。"]
    assert [r["source"] for r in rows] == ["客語講⟦做得⟧。", "壞了。"]
    assert not any(mark in json.dumps(wire, ensure_ascii=False) for mark in "⟦⟧")


def test_the_console_shows_the_stored_message_raw_and_the_users_view_without_marks():
    from hakka_service.console import present_debug
    message = {"id": "m", "role": "assistant", "content": [{"type": "text", "text": "就是⟦做得⟧。"}]}
    shown = present_debug(message)
    assert shown["raw_json"]["content"][0]["text"] == "就是⟦做得⟧。"  # the stored evidence, as stored
    assert shown["user_display"]["content"][0]["text"] == "就是做得。"
