"""A scripted gohakka Pro for the integration tests (no network).

Translating to Hakka answers `客<dialect>：<text>`, so a test sees which dialect
and which text were sent. Text containing FAIL_MARK answers 503 instead: a
controllable translation failure (#13). Every request's form fields are kept.
"""
import httpx

FAIL_MARK = "譯不了"


def hakka(dialect: str, text: str) -> str:
    return f"客{dialect}：{text}"


class ScriptedGohakka:
    def __init__(self):
        self.requests: list[dict] = []

    def transport(self) -> httpx.MockTransport:
        async def handler(request):
            body = request.content.decode()
            fields = dict(part.split('"\r\n\r\n', 1) for part in body.split('name="')[1:])
            fields = {name: value.split("\r\n", 1)[0] for name, value in fields.items()}
            self.requests.append(fields)
            if FAIL_MARK in fields["text"]:
                return httpx.Response(503, json={"success": False})
            if fields["targetCode"] == "hak":
                return httpx.Response(200, json={"success": True, "data": {
                    "hak": [hakka(fields["dialectCode"], fields["text"])]}})
            return httpx.Response(200, json={"success": True, "data": {"zhTW": f"華：{fields['text']}"}})
        return httpx.MockTransport(handler)
