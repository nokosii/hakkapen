import json
import httpx
import pytest
from hakka_service.gemini import GeminiComposer


async def test_gemini_is_server_only_and_uses_structured_complete_responses():
    def handler(request):
        assert request.headers['x-goog-api-key'] == 'fixture-secret'
        assert 'fixture-secret' not in str(request.url) and 'fixture-secret' not in request.content.decode()
        assert json.loads(request.content)['generationConfig']['responseMimeType'] == 'application/json'
        return httpx.Response(200, json={'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '{"text":"完整草稿"}'}]}}]})
    result = await GeminiComposer('fixture-secret', transport=httpx.MockTransport(handler)).compose('提示詞')
    assert json.loads(result[0]) == {'text': '完整草稿'}
    assert result[1:3] == ([], []) and result[3]['provider'] == 'gemini'
    assert 'fixture-secret' not in json.dumps(result)


@pytest.mark.parametrize('status,body', [(429, {}), (200, {'candidates': [{'finishReason': 'MAX_TOKENS'}]}), (200, {'candidates': []})])
async def test_unavailable_or_incomplete_gemini_keeps_existing_composer(status, body):
    async def fallback(prompt): return '{"text":"備援完整草稿"}', [], [], {'provider': 'hakkagpt_api'}
    result = await GeminiComposer('fixture', fallback=fallback, transport=httpx.MockTransport(lambda _: httpx.Response(status, json=body))).compose('提示詞')
    assert result[3] == {'provider': 'hakkagpt_api', 'fallback_from': 'gemini'}
