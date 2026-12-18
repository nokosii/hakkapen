"""The session dialect for one Hakka utterance (#13): looked up now, else the one read at its speech start."""
import httpx

from hakka_voice.voice_bridge import VoiceBridge

SESSION = "11111111-1111-1111-1111-111111111111"


async def test_a_failed_lookup_keeps_the_dialect_read_at_speech_start():
    answers = [httpx.Response(200, json={"user_id": "1", "session_id": SESSION, "active_run_id": None,
                                         "dialect": "hailu"}),
               httpx.Response(200, json={"status": "running"}),
               httpx.Response(503, json={"error": "agent_service_unavailable"})]
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="1", session_id=SESSION,
                         transport=httpx.MockTransport(lambda _request: answers.pop(0)))
    await bridge.start()  # reads the session: hailu
    assert await bridge.session_dialect() == "hailu"
    await bridge.client.aclose()


async def test_the_lookup_reads_the_session_now():
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="1", session_id=SESSION,
                         transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={
                             "user_id": "1", "session_id": SESSION, "active_run_id": None, "dialect": "hailu"})))
    assert bridge.dialect == "sixian"
    assert await bridge.session_dialect() == "hailu"
    await bridge.client.aclose()
