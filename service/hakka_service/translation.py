"""The text-mode translation tools' answers, on gohakka-kit's gohakka Pro client.

The rules are V1's (ADR-0007..0010): the Hakka text is the API's text verbatim,
except exact user-approved headwords (ADR-0023), identified by their source;
pinyin only on request, at most 300 characters per call, the engine chosen by
length, and every failure a fixed string. One change: the dialect is not a
model argument but the session's dialect, read when the run started.

The HTTP call itself, the engine rule and the Hakka voice reply translation
(units, verbatim marks, failure streak) live in gohakka-kit (#31).
"""
import logging

import httpx
from gohakka_kit.core.translation import MAX_TRANSLATE_TEXT_LENGTH
from gohakka_kit.service.gohakka_pro import GohakkaProClient

from .session_settings import DIALECT_LABELS, DIALECTS, unsupported_dialect
from .approved_vocabulary import approved_headword

logger = logging.getLogger("hakka.translation")

TRANSLATE_TEXT_TOO_LONG_ERROR = "翻譯文字不可超過 300 字"
MAX_TOOL_CHARS = 20000


def bounded_text(text: str) -> str:
    """Cap one tool result, as V1 does, so a huge page cannot flood the context."""
    if len(text) <= MAX_TOOL_CHARS:
        return text
    notice = f"\n\n[內容已截斷，原始長度: {len(text)} 字元]"
    return f"{text[: MAX_TOOL_CHARS - len(notice)]}{notice}"


class HakkaTranslator(GohakkaProClient):
    """gohakka Pro with the tools' answers: ``to_hakka`` / ``to_chinese`` never raise, they return text."""

    async def _post(self, text: str, target: str, dialect: str) -> dict | str:
        if not self.api_key:
            return "缺少 GOHAKKA_PRO_API_KEY 環境變數"
        try:
            response = await self.request(text, target, dialect)
        except httpx.HTTPStatusError as error:
            logger.warning("translation_failed", extra={"status": error.response.status_code})
            return f"HTTP 錯誤 {error.response.status_code}"
        except Exception as error:
            logger.warning("translation_failed", extra={"exc_type": type(error).__name__})
            return "翻譯 API 請求失敗"
        try:
            body = response.json()
        except Exception:
            return "翻譯 API 回應格式錯誤"
        if not isinstance(body, dict):
            return "翻譯 API 回應格式錯誤"
        if body.get("success") is not True:
            return "翻譯 API 回應錯誤"
        if not isinstance(body.get("data"), dict):
            return "翻譯 API 回應格式錯誤"
        return body["data"]

    async def _translate(self, text: str, target: str, dialect: str) -> dict | str:
        """The API's data, or the fixed error string the tool returns instead (ADR-0010)."""
        if len(text) > MAX_TRANSLATE_TEXT_LENGTH:
            return TRANSLATE_TEXT_TOO_LONG_ERROR
        if dialect not in DIALECTS:
            return unsupported_dialect(dialect)
        return await self._post(text, target, dialect)

    async def to_hakka(self, text: str, dialect: str, include_pinyin: bool = False) -> str:
        # Only approved exact headwords bypass machine translation (ADR-0023).
        # Preserve validation and never reuse the old word's pinyin after a correction.
        if dialect in DIALECTS:
            approved = approved_headword(text, include_pinyin)
            if approved is not None:
                return approved
        data = await self._translate(text, "hak", dialect)
        if isinstance(data, str):
            return data
        hak = data.get("hak")
        if not isinstance(hak, list) or not all(isinstance(segment, str) for segment in hak):
            return "翻譯 API 回應格式錯誤"
        if not any(segment.strip() for segment in hak):
            return "翻譯 API 回應格式錯誤"
        return _with_pinyin(f"客語（{DIALECT_LABELS[dialect]}）：{''.join(hak)}", data, include_pinyin)

    async def to_chinese(self, text: str, dialect: str, include_pinyin: bool = False) -> str:
        data = await self._translate(text, "zh-TW", dialect)
        if isinstance(data, str):
            return data
        zh_tw = data.get("zhTW")
        if not isinstance(zh_tw, str) or not zh_tw.strip():
            return "翻譯 API 回應格式錯誤"
        return _with_pinyin(f"華語：{zh_tw}", data, include_pinyin)


def _with_pinyin(text: str, data: dict, include_pinyin: bool) -> str:
    pinyin = _pinyin_line(data) if include_pinyin else ""
    if pinyin is None:
        return "翻譯 API 回應格式錯誤"
    return bounded_text(text + pinyin)


def _pinyin_line(data: dict) -> str | None:
    pinyin = data.get("pinyin")
    if pinyin is None or pinyin == []:
        return ""
    if not isinstance(pinyin, list) or not all(isinstance(segment, str) for segment in pinyin):
        return None
    joined = " ".join(segment for segment in pinyin if segment.strip())
    return f"\n拼音：{joined}" if joined else ""
