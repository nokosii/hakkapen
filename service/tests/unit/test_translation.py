"""gohakka Pro translation keeps V1's rules (ADR-0007..0010); the dialect comes from the session."""
import httpx
import pytest

from gohakka_kit.core.translation import engine_by_length as translation_engine

from hakka_service.translation import HakkaTranslator, MAX_TOOL_CHARS, bounded_text

URL = "https://api.gohakka.test/v3/pro/text/translations"


def translator(answer, requests, *, api_key="gk-key"):
    async def handler(request):
        requests.append(request)
        return answer(request) if callable(answer) else answer
    return HakkaTranslator(api_key=api_key, url=URL, timeout=5, transport=httpx.MockTransport(handler))


def form(request) -> dict:
    """The multipart fields of a translation request."""
    body = request.content.decode()
    fields = {}
    for part in body.split("--" + request.headers["content-type"].split("boundary=")[1])[1:-1]:
        head, _, value = part.partition("\r\n\r\n")
        name = head.split('name="')[1].split('"')[0]
        fields[name] = value.rstrip("\r\n")
    return fields


def ok(data):
    return httpx.Response(200, json={"success": True, "data": data})


async def test_to_hakka_returns_the_api_text_verbatim_without_pinyin_by_default():
    requests = []
    tool = translator(ok({"hak": ["今晡日", "天時恁好"], "pinyin": ["gimˊ", "buˊ"]}), requests)
    assert await tool.to_hakka("今天天氣很好", "sixian") == "客語（四縣）：今晡日天時恁好"
    assert form(requests[0]) == {"text": "今天天氣很好", "targetCode": "hak", "dialectCode": "sixian",
                                 "engine": "dict"}
    assert requests[0].headers["Authorization"] == "Bearer gk-key"


@pytest.mark.parametrize("dialect", ["sixian", "hailu"])
async def test_approved_headword_wins_without_calling_machine_translation(dialect):
    requests = []
    tool = translator(ok({"hak": ["啄木鳥"], "pinyin": ["unverified"]}), requests)
    answer = await tool.to_hakka("啄木鳥", dialect, include_pinyin=True)
    assert "客語：啄樹鳥" in answer and "使用者校訂詞彙" in answer
    assert "尚無這筆校訂詞的核定拼音" in answer and "unverified" not in answer
    assert requests == []


async def test_approved_headword_still_rejects_an_unsupported_dialect():
    requests = []
    answer = await translator(ok({}), requests).to_hakka("啄木鳥", "dapu")
    assert "不支援的腔調" in answer and requests == []


async def test_approved_headword_does_not_rewrite_a_sentence():
    requests = []
    answer = await translator(ok({"hak": ["啄木鳥在樹上"]}), requests).to_hakka("啄木鳥在樹上", "sixian")
    assert answer == "客語（四縣）：啄木鳥在樹上" and len(requests) == 1


async def test_pinyin_only_when_requested_and_verbatim():
    requests = []
    tool = translator(ok({"hak": ["𠊎食飽飽咧"], "pinyin": ["ngaiˊ", " ", "siid"]}), requests)
    assert await tool.to_hakka("我吃飽了", "hailu", include_pinyin=True) == "客語（海陸）：𠊎食飽飽咧\n拼音：ngaiˊ siid"
    # include_pinyin is never sent to the API.
    assert "include_pinyin" not in form(requests[0])


@pytest.mark.parametrize("pinyin", [None, [], ["", "  "]])
async def test_missing_pinyin_is_omitted_not_guessed(pinyin):
    data = {"hak": ["你好"]} if pinyin is None else {"hak": ["你好"], "pinyin": pinyin}
    assert await translator(ok(data), []).to_hakka("你好", "sixian", include_pinyin=True) == "客語（四縣）：你好"


async def test_the_session_dialect_is_the_dialect_sent():
    requests = []
    tool = translator(ok({"zhTW": "我吃飽了"}), requests)
    assert await tool.to_chinese("𠊎食飽飽咧", "hailu") == "華語：我吃飽了"
    assert form(requests[0])["dialectCode"] == "hailu" and form(requests[0])["targetCode"] == "zh-TW"


@pytest.mark.parametrize(("length", "engine"), [(1, "dict"), (10, "dict"), (11, "model"), (50, "model"),
                                                (51, "dict"), (300, "dict")])
def test_engine_is_routed_by_length(length, engine):
    assert translation_engine("字" * length) == engine


async def test_over_300_characters_is_refused_without_a_request():
    requests = []
    assert await translator(ok({}), requests).to_hakka("字" * 301, "sixian") == "翻譯文字不可超過 300 字"
    assert requests == []


async def test_unknown_dialect_is_refused_without_a_request():
    requests = []
    text = await translator(ok({}), requests).to_hakka("你好", "kejia")
    assert "sixian" in text and "hailu" in text and requests == []


@pytest.mark.parametrize(("answer", "expected"), [
    (httpx.Response(500, json={"detail": "boom"}), "HTTP 錯誤 500"),
    (httpx.Response(200, text="not json"), "翻譯 API 回應格式錯誤"),
    (httpx.Response(200, json={"success": False}), "翻譯 API 回應錯誤"),
    (httpx.Response(200, json={"success": True, "data": []}), "翻譯 API 回應格式錯誤"),
    (ok({"hak": ["", " "]}), "翻譯 API 回應格式錯誤"),
    (ok({"hak": "不是清單"}), "翻譯 API 回應格式錯誤"),
])
async def test_failures_are_fixed_strings(answer, expected):
    assert await translator(answer, []).to_hakka("你好", "sixian") == expected


async def test_network_failure_and_missing_key_are_fixed_strings():
    def refuse(_request):
        raise httpx.ConnectError("refused secret-host")
    assert await translator(refuse, []).to_hakka("你好", "sixian") == "翻譯 API 請求失敗"
    assert await translator(ok({}), [], api_key="").to_hakka("你好", "sixian") == "缺少 GOHAKKA_PRO_API_KEY 環境變數"


def test_tool_text_is_capped_like_v1():
    capped = bounded_text("字" * (MAX_TOOL_CHARS + 5))
    assert len(capped) == MAX_TOOL_CHARS and capped.endswith("字元]")
