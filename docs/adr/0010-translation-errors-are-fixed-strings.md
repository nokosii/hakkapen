# Translation API errors are fixed strings

When the Gohakka Pro call fails, `_post_translate` (`hakkagpt/tools/translate.py`) returns a fixed Chinese message such as `翻譯 API 請求失敗` or `翻譯 API 回應格式錯誤`, or only the HTTP status (`HTTP 錯誤 <status>`). It never echoes the upstream response body, the bearer token (`GOHAKKA_PRO_API_KEY`) or exception text. These strings reach the model and can end up in user-visible replies, so passing upstream detail through could leak the key or internal information.
