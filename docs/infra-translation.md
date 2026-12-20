# 新版 GoHakka 短句翻譯候選

接入 gohakka-infra 的 `POST /v1/translate`（#144），以表單送 `text`、`source`、`dialect_id`、`top_k=3`。認證由伺服器送 Bearer JWT，不是語音服務的 ghk_ 金鑰，不傳到瀏覽器。

知識庫仍先完成檢索與充分性判斷。知識庫足夠就直接回答；不足才進翻譯階段。只有明確文句／日常翻譯且實際原文為單行、最多 180 字時，才請求三個候選。情境寫字桌的用途、腔調、情境等欄位不當作原文。文化、歷史、詞義問題仍以翻譯取得線索，再進網路搜尋，不以機器譯文取代文化答案。

新詩、全文草稿、潤稿及多行／長文維持原有單一翻譯流程，不開啟 top_k 多候選；AI 草稿的逐段翻譯不經此新 adapter。新的服務失敗時，翻譯階段仍可使用原 HakkaGPT 單一譯文備援；成功取得單一譯文會明示，而不是冒稱已取得三個。翻譯仍不足時才進網路階段。

## 顯示與證據

- 候選標記「機器翻譯 · 未經覆核」，`source_type=machine_translation`、`source_level=MT`，不列為 L1–L4 原始知識來源，不產生辭典 citation 或知識庫命中。
- 只在回答正文呈現第一個譯文，但保留所有實際候選以供選用／略過／帶入草稿。後續候選不因未出現在正文而隱藏。
- `probability` 是本次保留候選之間的相對機率，不是正確率。若上游合併相近說法而少於三個，就如實顯示，不補造。候選經代詞校對改字時不再顯示原始譯文的機率。
- API 沒有拼音欄位；明確要求拼音時仍呼叫既有服務，但只有譯文相同才附讀音，且未經覆核。不同譯文的拼音不互相套用。
- 翻華語的回答不產生客語朗讀單位，也不加入客語詞彙複習。四縣／海陸以外的生成建置門檻維持原規則。

## 部署設定

| 變數 | 用途 |
|---|---|
| GOHAKKA_TRANSLATE_URL | 目前為 `https://gi.ouob.net`，程式附加 `/v1/translate`。 |
| GOHAKKA_TRANSLATE_TOKEN | 該 infra 服務的 JWT。只設定在本機私密 env 或 Render Environment，不提交 Git。與 GOHAKKA_TTS_TOKEN 分開。 |

本機私密 env 已設定並實際驗證。兩個 GitHub 儲存庫不含權杖；Render 需另設定上述 token，程式碼上傳不會同步本機秘密。Blueprint 已加入欄位；手動建立的服務請在 Environment 補上。`/healthz` 的 `translationCandidatesEnabled=true` 表示有設定新服務金鑰，不代表每次推論一定可用。未設定時保留舊翻譯。

## 驗證

新增 26 項單元案例涵蓋表單／方向／腔調、候選結構與機率檢查、知識庫命中禁止呼叫、文化問題三階段順序、長文／多行不啟用、少於三個不補造、401／422／503 備援、拼音不錯配及代詞澄清。瀏覽器案例驗證第一個譯文以外的候選仍可見，均標未經覆核且沒有辭典引用。

本機實際以「請把『我想跟你一起去市場買菜。』翻成海陸客語」走主對話：知識庫 no_match → hakka_translate translated，取得三個候選，無辭典 citations，未啟動網路。使用原服務的全文與新詩測試仍在既有回歸中。

上游契約：[README](https://github.com/AIHakkaLab/gohakka-infra/blob/54c084fe6f691ae5a90a3c9402ed4db00c91877b/README.md#L542-L571)、[API](https://github.com/AIHakkaLab/gohakka-infra/blob/54c084fe6f691ae5a90a3c9402ed4db00c91877b/docs/api.md#L74-L84)。本次未改動或部署 gohakka-infra。

完整後端回歸 139 項通過；瀏覽器 15 項通過；Svelte／TypeScript 檢查與正式建置成功。

## Render 線上驗證

在 https://hakkapen.onrender.com 使用真實瀏覽器與實際服務：健康檢查 `translationCandidatesEnabled=true`；短句取得三個海陸候選，三張卡片均標示機器翻譯／未經覆核，第三個可以選用，沒有辭典來源卡片。自由寫字桌新詩回 HTTP 200、四行、單一文稿；散文回 HTTP 200、81 字、單一文稿。兩者 `machine_translation` 候選數均為 0，預覽與實際 API 的單一 `text` 相同。

依使用者後續設定，來源卡片預設收合，點選摘要才展開。此處不影響翻譯候選的顯示與選用；本機來源卡片收合／展開與相關瀏覽器測試四項通過。
