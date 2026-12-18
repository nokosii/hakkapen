"""Server-only Gemini composition, with the existing HakkaGPT adapter as backup."""
import json
import logging
import re

import httpx

log = logging.getLogger(__name__)


class GeminiComposer:
    def __init__(self, api_key, model='gemini-2.5-flash', *, fallback=None, transport=None):
        if not re.fullmatch(r'[a-zA-Z0-9._-]+', model): raise ValueError('invalid_gemini_model')
        self.key = api_key
        self.model = model
        self.fallback = fallback
        self.transport = transport

    async def compose(self, prompt):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15), transport=self.transport) as client:
                response = await client.post(
                    f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent',
                    headers={'x-goog-api-key': self.key},
                    json={'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
                          'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.5, 'maxOutputTokens': 12000}})
                response.raise_for_status()
            body = response.json()
            candidates = body.get('candidates', [])
            if not candidates or candidates[0].get('finishReason') != 'STOP': raise ValueError('incomplete_gemini_response')
            parts = candidates[0].get('content', {}).get('parts', [])
            text = ''.join(part['text'] for part in parts if isinstance(part.get('text'), str) and not part.get('thought'))
            if not text.strip(): raise ValueError('empty_gemini_response')
            if not isinstance(json.loads(text), dict): raise ValueError('invalid_gemini_json')
            return text, [], [], {'provider': 'gemini', 'model': self.model, 'response_id': body.get('responseId')}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            # Never log upstream response bodies or URLs containing secrets.
            log.warning('gemini_composition_unavailable')
            if self.fallback is None: raise ValueError('gemini_composition_unavailable') from None
            text, calls, results, evidence = await self.fallback(prompt)
            return text, calls, results, {**evidence, 'fallback_from': 'gemini'}
