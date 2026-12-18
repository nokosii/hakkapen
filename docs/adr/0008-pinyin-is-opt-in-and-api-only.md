# Pinyin is opt-in and taken only from the translation API

Replies show Hakka characters only, unless the user explicitly asks for pinyin, romanisation or pronunciation.

- Both translation tools take `include_pinyin: bool = False` (`hakkagpt/tools/translate.py`). The flag is local to the tool: it is never sent to the API and never causes a second call. The tool just keeps or drops the API's `pinyin` field.
- Displayed pinyin must be the API's tone-mark pinyin, copied verbatim. There is no local transliteration or correction, and pinyin or tone numbers from Ragflow or web search must not leak into replies.
- A standing preference ("always add pinyin") lasts for the conversation until withdrawn. A one-off request applies to that reply only. See the "## 拼音" section in `hakkagpt/agents/prompts.py`.

We made pinyin opt-in because always-on pinyin gave users annotations they had not asked for, and widened the room for the model to rework or invent pinyin in its final reply.
