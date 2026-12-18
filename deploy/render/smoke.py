"""Check the built container's readiness and private token exchange, without paid APIs."""
import http.cookiejar
import json
import sys
import time
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

base = sys.argv[1].rstrip('/')
client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
for _ in range(60):
    try:
        with client.open(base + '/healthz', timeout=2) as response:
            if json.load(response).get('ok'): break
    except (OSError, URLError): time.sleep(1)
else: raise SystemExit('Container readiness failed')
request = Request(base + '/testui/token', data=b'{"user_id":"smoke-user"}', headers={'Content-Type': 'application/json'})
with client.open(request, timeout=10) as response: identity = json.load(response)
assert identity['user_id'].startswith('visitor-') and identity['token']
request = Request(base + '/api/v2/assistant/sessions', headers={'Authorization': 'Bearer ' + identity['token']})
with client.open(request, timeout=10) as response: assert isinstance(json.load(response), list)
request = Request(base + '/api/v2/assistant/sessions', data=b'{}', headers={'Authorization': 'Bearer ' + identity['token'], 'Content-Type': 'application/json'})
with client.open(request, timeout=10) as response: session = json.load(response)['session_id']
request = Request(base + f'/api/v2/assistant/sessions/{session}/messages', headers={'Authorization': 'Bearer ' + identity['token']})
with client.open(request, timeout=10) as response: assert json.load(response)['items'] == []
print('Container readiness, anonymous identity and private API authentication passed.')
