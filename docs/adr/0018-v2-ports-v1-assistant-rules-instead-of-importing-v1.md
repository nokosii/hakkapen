# V2 ports V1's assistant rules instead of importing V1 code

V2's Hakka assistant keeps V1's behaviour: the system prompt rules, `hakka_translate` / `hakka_to_chinese` with their fixed error strings, the 300-character limit, pinyin on request, length-based engine routing, the optional RAGFlow knowledge base and compression at 200k tokens keeping the two latest messages. V2 carries these over as its own copies under `v2/service/hakka_service/` (`prompts.py`, `translation.py`, `ragflow.py`, `compression.py`); it never imports `hakkagpt`.

- V1 is replaced, then deleted, once V2 is accepted (V2-COEXIST); an import would tie V2 to code scheduled for removal and to V1's AgentScope 1 and settings loader.
- V2 is its own project with its own lock (ADR-0015); importing `hakkagpt` would pull V1's dependencies into it.
- Four things differ on purpose. The dialect is the session's setting, not a model argument: the translation tools read it once per run, and the `set_dialect` tool changes it from the next turn. Web search is Morari's `search_web` (SerpApi, Serpent, Tavily, SerpsBot, fastest first, with failure cooldown) plus `read_url`, which reads only public http(s) addresses because the Agent Service sits on the internal network. Compression is a middleware with V1's rule, because AgentScope 2 compresses by ratios of the model's context size. The pinyin rule is spelled out more sharply (#10): the prompt and both `include_pinyin` descriptions say 怎麼講/怎麼說 ask for a translation and 怎麼念/怎麼唸/怎麼發音 for pinyin, and pinyin seen in earlier replies, the knowledge base or search results is no request; V1's rule (ADR-0008) is unchanged in meaning, so V1 keeps its wording.

## Consequences

- A change to V1's rules before the switch must be repeated in V2; `tests/unit/test_prompts.py` lists the rules that must stay.
- Both copies are deleted together with V1 after the switch, leaving V2's as the only one.
