"""A Hakka voice turn quoting Hakka on the real model and the real gohakka Pro (#31, ADR-0020).

The voice worker's side is driven over HTTP as in the integration tests; the
assistant (OpenRouter) and the translation (gohakka Pro) are real. Asked what a
Hakka word means, the assistant quotes it in ⟦…⟧: the word is shown and spoken
as said, never sent to translation, and no mark reaches the status or history.

Budget per run: about 3 OpenRouter calls, at most 6 gohakka Pro.
"""
import json
import re
from uuid import uuid4

from ..integration.conftest import SERVICE_TOKEN
from ..integration.flows import new_session
from ..integration.test_verbatim_marks import stored_texts
from ..integration.test_voice import Voice
from .test_assistant_real import real_stack

SPAN = re.compile("⟦([^⟦⟧]*)⟧")


async def test_a_quoted_hakka_word_is_spoken_as_said_and_never_retranslated(stack_urls, api_key, sync_engine):
    calls, translations = [], []
    async with real_stack(stack_urls, calls, translations) as running:
        user_id = f"e2e-{uuid4().hex[:8]}"
        client = running.client(api_key[1], user_id)
        service = running.service_client({"X-Service-Token": SERVICE_TOKEN})
        try:
            session_id = await new_session(client)
            voice = Voice(service, user_id, session_id)
            request_id = await voice.start()
            await voice.event(request_id, "end")
            await voice.event(request_id, "final", text="「做得」係麼个意思？", language="hak",
                              language_source="auto", dialect="sixian")
            outcome = await voice.outcome(request_id)
            history = (await client.get(f"/api/v2/assistant/sessions/{session_id}/messages")).json()["items"]
        finally:
            await client.aclose()
            await service.aclose()
    written = "".join(stored_texts(sync_engine, session_id))
    spans = [span for span in SPAN.findall(written) if span.strip()]
    report = {"written": written, "shown": outcome.get("reply"), "units": outcome.get("units"),
              "sent": [t["text"] for t in translations if t.get("targetCode") == "hak"], "tools": calls}
    print(json.dumps(report, ensure_ascii=False, indent=1))

    assert outcome["status"] == "completed", report
    shown = outcome["reply"]
    # The assistant marked the Hakka it quoted; the stored message keeps the marks.
    assert spans and any("做得" in span for span in spans), report
    # Each marked span is shown exactly as written and never reached gohakka Pro.
    for span in spans:
        assert span in shown, report
        assert not any(span in sent for sent in report["sent"]), report
    # No mark reaches the status or history.
    assert "⟦" not in json.dumps([outcome, history[-1]], ensure_ascii=False), report
    assert [b["text"] for b in history[-1]["content"] if b.get("type") == "text"] == [shown]
