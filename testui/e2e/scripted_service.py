"""The real Agent Service for the test front end's Playwright run, with a scripted model.

Everything is real (Coordinator, PostgreSQL, Redis, gateway, streaming) except the model, which
streams a fixed reply slowly so queueing, promotion, stopping and recovery can be seen on screen.
A message the test stops or promotes past (it contains HOLD_MARKERS) streams until it is cancelled, so it
is still running when the test clicks, however loaded the host is.

For the voice run (`--voice`), Hakka replies are translated by the real gohakka Pro, except the reply
sentence containing FAILING_SENTENCE, whose translation request fails (503) every time: that unit is
shown and spoken in Mandarin with its label 此段為華語. With HAKKA_TESTUI_E2E_LONG_VOICE_MARKER set, a voice
reply is only `收到「<text>」。` unless the text holds the marker (fewer real speech requests, #47).
Run from service: `PYTHONPATH=. uv run --locked python ../testui/e2e/scripted_service.py --port P`,
configured by the environment like `python -m hakka_service`.
"""
import argparse
import asyncio
import os
import re

import httpx
import uvicorn
from agentscope.message import TextBlock
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse

from hakka_common.logs import setup_logging
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

BODY = ("客語「你好」講「𠊎好」，「謝謝」講「承蒙你」。這係測試用个固定回覆，"
        "會一段一段慢慢送出，好試看排隊、插隊、停止同斷線恢復。")
PIECE = 4
# Replies to these messages stream until cancelled: the test stops or promotes past them while they run.
HOLD_MARKERS = ("第一題", "很長")
FAILING_SENTENCE = "固定回覆"
# Voice runs answer in two long sentences: about 20 s of speech (time to interrupt it) for two speech
# requests, as xAI is billed per sentence. The second holds FAILING_SENTENCE.
VOICE_BODY = ("客語「你好」講「𠊎好」，「謝謝」講「承蒙你」，「早安」講「天光日好」，「再見」講「好行」，"
              "這兜係日常生活上常用个客家話。這係測試用个固定回覆，會一段一段慢慢送出，"
              "好試看插話、改語言同斷線恢復，聽到這句就代表回覆還在播放。")


class SlowModel(MiddlewareBase):
    """Answers every model call with `收到：「<text>」。` plus a fixed paragraph, a few characters at a time."""

    def __init__(self, delay: float, voice: bool = False, long_voice_marker: str = ""):
        self.delay, self.voice, self.long_voice_marker = delay, voice, long_voice_marker

    async def on_model_call(self, agent, input_kwargs, next_handler):
        texts = [message.get_text_content() for message in input_kwargs["messages"] if message.role == "user"]
        text = texts[-1] or ""
        reply = f"收到「{text}」，{VOICE_BODY}" if self.voice else f"收到：「{text}」。{BODY}"
        if self.voice and self.long_voice_marker and self.long_voice_marker not in text:
            # The kit-rules run (#47) spends real speech quota only where a long reply is needed (停 over it).
            reply = f"收到「{text}」。"
        held = not self.voice and any(marker in text for marker in HOLD_MARKERS)
        delay = self.delay

        async def stream():
            streamed = ""
            while True:
                for start in range(0, len(reply), PIECE):
                    piece = reply[start:start + PIECE]
                    streamed += piece
                    yield ChatResponse(content=[TextBlock(text=piece)], is_last=False)
                    await asyncio.sleep(delay)
                if not held:
                    break
            yield ChatResponse(content=[TextBlock(text=streamed)], is_last=True)
        return stream()


class FailOneSentence(httpx.AsyncBaseTransport):
    """gohakka Pro through the network, except a translation of FAILING_SENTENCE, which gets a 503."""

    def __init__(self):
        self.inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        body = await request.aread()
        if FAILING_SENTENCE.encode() in body:
            return httpx.Response(503, json={"success": False, "message": "e2e: this sentence fails"})
        return await self.inner.handle_async_request(request)

    async def aclose(self):
        await self.inner.aclose()


class EchoTitles:
    """Titles the session with its first message's first 12 characters."""

    async def generate(self, prompt: str) -> str:
        found = re.search(r"<first_user_message>\n(.*?)\n</first_user_message>", prompt, re.S)
        return (found.group(1) if found else "測試對話").strip()[:12]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--voice", action="store_true", help="real gohakka Pro, one sentence failing")
    args = parser.parse_args()
    setup_logging(layer="agent-service")
    model = SlowModel(float(os.environ.get("HAKKA_TESTUI_E2E_PIECE_SECONDS", "0.25")), voice=args.voice,
                      long_voice_marker=os.environ.get("HAKKA_TESTUI_E2E_LONG_VOICE_MARKER", ""))

    async def scripted(*_args):
        return [model]
    app = create_service_app(ServiceSettings(), extra_middlewares=scripted, title_model=EchoTitles(),
                             translate_transport=FailOneSentence() if args.voice else None)
    uvicorn.run(app, host="127.0.0.1", port=args.port, timeout_graceful_shutdown=5, log_config=None,
                access_log=False)


if __name__ == "__main__":
    main()
