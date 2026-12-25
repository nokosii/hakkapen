# HakkaGPT profile 與遠端 RAGFlow

最新重新稽核、實際查詢順序及兩個 Render 網站的差異，見 [2026-12-25 檢查報告](remote-ragflow-audit-2026-12-25.md)。

本機已接上並實際驗證；Render 需設定下方環境變數後部署新版才會切換。帳號密碼未存入程式或 Git，RAGFlow 沿用帳號原有 API key，沒有建立新的金鑰。

## 查詢順序

遠端熟語典指定文件 → 其他已檢查的遠端文件 → 翻譯（短句保留三候選）→ 網路。

遠端模式不會用本機命中冒充遠端成功。熟語典的完整詞義命中直接顯示原文與拼音；文化、歷史、情境等問題先判斷片段是否足以回答，再使用 profile 整理回答。不能以只有部分相同字詞的熟語代替答案。主對話、獨立熟語典查詢、AI 草稿及潤稿的用詞查詢均已接遠端；新詩及全文草稿仍是單一文稿與原有單一翻譯。

Render 直接存取 RAGFlow 時實測收到非 JSON 的 HTTP 403；網址與金鑰已於 Render 管理頁核對，與本機 HTTP 200 的設定一致。知識庫帳號無法查看伺服器存取規則，不能據此斷言是哪條地區或防火牆規則。依「以現況處理」的要求，改用現有 HakkaGPT profile 的正式 RAG MCP 服務作連線備援，未修改防火牆、網路權限或金鑰。只有直接連線的非 JSON 403 才啟用；JSON 授權錯誤不會切換。

備援採用實際保存的 `mcp__ragflow__ragflow_retrieval` 工具輸出，不採用模型摘要。核對工具呼叫的集合、完整文件允許清單及查詢字串，再核對文件版本，保留 collection／document／chunk ID。`retrieval_transport=hakkagpt_profile_mcp` 表示此路徑。MCP 目前不提供即時 run／progress，因此此路徑以已完成 embedding 的稽核快照加上本次文件名稱、大小、chunk 數、更新日期核對，並明記 `live_embedding_status_available=false`；不能宣稱每次查詢都重新確認 embedding 狀態。直接 API 路徑仍核對即時狀態。版本變動或缺少版本資訊的文件不引用。詳見 ADR-0029。

Profile 名稱：`客天光｜遠端知識庫優先`，ID `78397328-aee9-4e68-89f4-0fdab98ddacd`。只建立／更新這份專用 profile，未改動內建 text／voice 或其他產品的 profile。保留目前內建文字規則、客家主體、代詞與引用規則，再加入實際 collection ID。提示詞快照見 `deploy/render/ragflow/system-prompt.txt`。

直接 API 由後端傳入 RAGFlow 的 `dataset_ids` 與 `document_ids`；MCP 路徑則核對已保存的工具呼叫參數，範圍不符或工具越序就停止，不採用其結果。profile 也用於已檢索片段的充分性審查與引用綁定回答；翻譯及網路各自維持受限制的既有階段。實際建立的遠端 session 必須回傳相同的 profile ID 才繼續。

## 確認的 collections

| 名稱 | collection／dataset ID |
|---|---|
| hk01 | 8ef714782e8011f1b01677abf4d4d3da |
| HCDC | bb37f1cc529011f1bf0dc1a411548994 |
| 客家語料｜01 客語辭典、認證與教學 | 91a44aa8f85411f18d1733c74a718767 |
| 客家語料｜02 期刊、文學與藝術 | fdfea2fcf85411f18d1733c74a718767 |
| 客家語料｜03 地方史、客庄與民俗 | 05c53f6ef85511f18d1733c74a718767 |
| 客家語料｜04 政策、研究與新聞 | 097a52d4f85511f18d1733c74a718767 |
| 客家語料｜05 海外客家與文化交流（目前無文件，不檢索） | 0e3df3a2f85511f18d1733c74a718767 |

優先熟語典：hk01 的 `客語熟語典[18K]-1.csv`，document ID `c6fd4c5c51f311f1bf0dc1a411548994`，7,665 rows／chunks。第一階段只查這個文件；hk01 的其他合格文件與其他集合留在第二階段。

## 文件及 embedding 檢查

實際列出 170 份文件並下載原始檔，檢查檔案大小、SHA-256、文字解碼、CSV 欄位完整性、JSON／JSONL 可解析性、XLSX ZIP CRC 及工作表可讀性；170 份皆通過這些結構檢查。8 份含 Unicode 替代字元警告，表示部分文字仍需人工校勘，檢索時丟棄含替代字元的片段，不能把結構通過等同文字完全正確。

可檢索文件 168 份，均為 DONE、progress=1、chunk_count>0 且來源可用。排除：

- `客發中心文資典藏.csv`：原始 CSV 結構可讀，embedding／解析狀態 FAIL；即使仍留有 8,900 chunks，也不引用。此處沒有重跑或刪除既有 chunks。
- `四縣腔辭典-1.xlsx`：依先前移除來源的要求繼續排除，未刪除使用者遠端原始資料。

原始檔只存在本機 outputs 的私密檢查資料夾，沒有提交到 Git。部署只包含檢查報告元資料與允許清單 `deploy/render/ragflow/collections.json`。執行查詢時會重新核對文件 run、progress、chunk_count、可用狀態、大小及 API 提供的更新時間；不符合快照的文件停用，需重新稽核再納入。

## Render 設定

| 變數 | 值 |
|---|---|
| HAKKA_KNOWLEDGE_MODE | `remote`；`local` 為明確切回本機模式 |
| RAGFLOW_API_URL | `https://ragflow.ouob.net` |
| RAGFLOW_API_KEY | 該 RAGFlow 帳號的既有 API key；不是登入密碼、HakkaGPT hkg_ 金鑰或翻譯 JWT |
| HAKKA_REMOTE_RAG_MANIFEST | 選填，預設使用部署內的 collections.json |
| HAKKA_RAG_PROFILE_FALLBACK | 選填，預設 `1`；設 `0` 關閉上述正式 MCP 備援 |

其餘 HakkaGPT、Gemini、短句翻譯及 TTS 設定沿用。profile ID 已在檢查清單內，不需另外填 System Prompt 或 profile ID。啟用 remote 模式卻缺少金鑰或清單時，啟動會報明確錯誤；不偷偷退回本機。`/healthz` 應有 `knowledgeBackend="remote_ragflow"`、`remoteProfileConfigured=true`；這只表示設定已載入，仍應實際查詢確認連線。

## 後續更新資料

依序執行（原始檔與完整報告選本機私密輸出位置）：

```powershell
python scripts/audit_remote_ragflow.py --env-file <私密env路徑> --output <私密檢查報告.json>
python scripts/setup_remote_profile.py --env-file <私密env路徑> --audit <私密檢查報告.json> --manifest deploy/render/ragflow/collections.json
```

這兩支指令只讀取 RAGFlow；第二支會建立或更新專用 HakkaGPT profile。新增文件須先完成結構檢查與 embedding／解析，再重新產生清單、測試並部署。不以更換本機檔案或只上傳文件，假設遠端已完成 embedding。

## 已執行的實際驗證

- 「形容火上加油的客語有哪些」：只走遠端熟語典階段，取得「火缽添油」「燒爐添炭」，collection／document／chunk ID 均指向實際遠端資料；沒有呼叫翻譯或網路。
- 「請介紹客庄擐雞酒的習俗」：熟語典不足後查其他遠端集合，引用 HCDC 與教育部客語知識庫原文；審查與回答的 session 已確認套用專用 profile。沒有用只有部分相同字詞的熟語當答案。
- 本機瀏覽器已確認兩詞、候選選用、來源預設收合及遠端定位；文化問題的來源卡片也能顯示，不會因文中未出現文件名而隱藏。
- 實際遠端備援測試：「請把『阿婆今天下午三點半去市場買菜。』翻成海陸客語」，熟語典及其他集合均不足後才呼叫翻譯，成功取得三個候選，未再搜尋網路。
- 固定單元測試驗證雙遠端階段不足才翻譯、再網路；文件未 ready／變動／撤回、HTTP 200 但業務錯誤、非允許文件、profile 未生效及工具越序都不冒充成功。
- Render 403 修復的本機實測：直接連線模擬相同 403，實際呼叫已部署的 HakkaGPT MCP，熟語典命中「火缽添油」「燒爐添炭」；「擐雞酒」則在第二階段命中 HCDC 與教育部原文，未呼叫翻譯或網路。
- 詞義反查加強後端回歸 179 項通過（含遠端整合 40 項）。前端未修改，原有檢查為 0 errors／0 warnings 且正式建置通過。這些自動測試不取代實際遠端查詢。

## 詞義與文化的逐筆審查

反查需核對整條熟語的語義與語用，不把核心詞只出現在例句、否定或反諷中的片段當直接說法；施事、受事也依原典解釋區分。不能因一筆相關，就把其他同字片段一併選入。詞義通過審查後直接呈現原典詞目與解釋，保留客語文字標記、拼音與來源，不再請模型改寫整份詞彙回答。

只有完整詞目或由詞義標記直接引出的完整釋義可走快速命中；詞義標記在前句、核心詞在後面的例句，仍須審查。文化問題同時審查跨來源脈絡，不因一筆詞目吻合就排除完整文獻；回答需交代文學記述、口述等資料性質，不擴大成普遍史實。這些為通用規則，沒有任何特定文化問題的固定答案。

固定回歸涵蓋「丟臉」與反諷厚臉皮的區別、部分「過年」字詞不能解釋完整文化詞語、例句不能冒充定義，以及文化資料不被簡短詞義排擠。

官方 RAGFlow 介面依據：[HTTP API](https://ragflow.io/docs/http_api_reference)。檔案檢查與文化回答仍不代替真人專家校勘。
