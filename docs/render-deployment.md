# HakkaPen：Render 部署

這個版本保留目前完整介面與流程：查詢對話、自由寫字桌、八用途情境寫字桌、AI 客語草稿、散文／故事／新詩、對象與語氣、全文潤稿、預覽與還原、文字下載、四縣／海陸朗讀，以及依附件恢復的來源卡片、候選選擇與詞卡對照。

## 一次部署

1. 在 Render 以 Blueprint 連接 `https://github.com/nokosii/hakkapen` 的 `main`，使用根目錄 `render.yaml`。
2. 在環境設定填入 `GEMINI_API_KEY`、原 HakkaGPT 的 `HAKKA_TESTUI_API_KEY` 與語音 `GOHAKKA_TTS_TOKEN`。不可把值寫入 Git、Dockerfile 或任何 `PUBLIC_` 變數。`HAKKA_LOCAL_API_KEY` 可由 Blueprint 產生；手動建立服務未設定時，程式自動產生，保存到 `/var/data/hakkapen/internal-api-key`，重啟沿用同一值，且不在日誌顯示。若你有設定該環境變數，仍優先使用環境變數。
3. 保留 Blueprint 的持久磁碟 `/var/data`。目前 Render 持久磁碟需要付費服務，Blueprint 使用 `0.5c-512mb` 與 1 GB 磁碟；建立前可在 Dashboard 檢查費用。
4. 服務就緒後開啟 Render 分配的網址，`/healthz` 應回傳 `ok: true`。啟動器會使用 `RENDER_EXTERNAL_URL` 設定正式網站 Origin。

[Deploy to Render](https://render.com/deploy?repo=https://github.com/nokosii/hakkapen.git)

## 手動建立 Web Service

如果不用 Blueprint，而是直接建立 Web Service，請確認：

| 設定 | 值 |
| --- | --- |
| Language / Runtime | Docker |
| Branch | main |
| Root Directory | 留空（儲存庫根目錄） |
| Dockerfile Path | `./Dockerfile` |
| Docker Build Context Directory | `.` |
| Docker Command | 留空，使用映像內建啟動指令 |
| Health Check Path | `/healthz` |

根目錄 Dockerfile 與 `deploy/render/Dockerfile` 相同，兩個入口都支援。CI 使用預設的 `docker build .` 驗證。不要將 Root Directory 設成 `testui` 或 `deploy/render`，因為建置需要整個儲存庫的前端、後端與熟語典。

若遇到 `failed to read dockerfile: open Dockerfile: no such file or directory`，請先確認部署的是包含根目錄 Dockerfile 的最新 main 提交，並套用上表設定後重新部署。

## 後端與保存

一個 Docker 服務啟動 Node 22 的正式 SvelteKit 前端與 Python 3.13 API，API 只綁定 `127.0.0.1`。前端使用同網域代理；不需要把使用者電腦的 localhost 暴露到網路。健康檢查與子程序退出會一起管理，關閉服務也會關閉兩個程序。

Gemini（預設 `gemini-2.5-flash`，可用 `GEMINI_MODEL` 調整）處理創作與潤稿；Gemini 暫時不可用時保留既有 HakkaGPT 產稿備援。知識查詢仍優先熟語典，資料不足依序翻譯、網路。客語全文仍取自真正的翻譯工具，不由 Gemini 自行編造客語；朗讀繼續使用 GoHakka。

查詢失敗會區分「真的沒有搜尋結果」與「備援服務連線、授權或回傳失敗」。HTTP 狀態與失敗階段留在請求追蹤及伺服器日誌，不記錄金鑰；服務錯誤不再用「請換個說法」掩蓋。暫時性失敗會在同一階段重試一次，401／403 與實際的工具越序不重試，知識庫→翻譯→網路的順序維持不變。

部署包包含熟語典的 7,665 筆索引，沒有另外四份已移除的來源。啟動時將索引放到 `/var/data/hakkapen/priority-knowledge.sqlite3`，版本變更只更新知識檔。`local-chat.sqlite3`、`sovereignty.sqlite3` 與使用者令牌對應留在同一持久磁碟；翻譯工具全文稽核僅於研究全文設定開啟且使用者同意時保存，不會因重新部署被知識檔覆蓋。共用用詞表是本機 canonical TSV 的原樣部署快照，放在 `deploy/render/hakka`；沒有另外編輯一套規則。

不同瀏覽器由伺服器的 HttpOnly cookie 區分；Render 模式不接受前端任選他人的 user ID。本機測試帳號與舊測試入口維持本機模式，正式模式不共用 `tester-a`。匿名訪客需保留瀏覽器 cookie 才能繼續存取自己的對話；這不是跨裝置帳號系統。

草稿與表單設定繼續保存在使用者自己的瀏覽器。新的 `onrender.com` 網域無法自動讀取舊 localhost 的瀏覽器儲存內容，切換前可用現有的下載／複製功能移轉。GitHub 不包含本機私人對話、翻譯留存檔、瀏覽器測試資料或任何金鑰。

## 驗證

- `render.yaml` 以 Render 官方 JSON schema 驗證。
- `testui/scripts/render-production-smoke.mjs` 使用正式 Node build 與乾淨的 Python runtime，實際驗證 Gemini、翻譯、潤稿、朗讀、知識庫、八用途、訪客隔離與手機版。
- `.github/workflows/render-ci.yml` 執行輕量後端測試、前端檢查與正式建置，並實際建置 Render Docker 映像。
- 部署不需要安裝原始 AgentScope、PostgreSQL 或 Redis；完整上游原始碼仍保留供後續維護。

參考：[Gemini generateContent](https://ai.google.dev/api/generate-content)、[Render Blueprint](https://render.com/docs/blueprint-spec)、[Render 持久磁碟](https://render.com/docs/disks)。
## 「我們」的翻譯規則

部署版與共用資料夾的 `pronoun_rules.txt` 同步：不包含聽話者用「𠊎兜」（南四縣腔也可用「𠊎等」）；包含聽話者用「𫣆／𫣆兜」。一般四縣與海陸翻譯不會自動套用南四縣的「𠊎等」。

翻譯後如涉及第一人稱複數，使用原文語境進行代詞校對，只接受這些複數形式間的修改，保留 GoHakka 原始輸出供查核。語境不明時，對話先詢問是否包含聽話者；AI 草稿則保留原稿，提示補充說話對象。潤稿與原意審查也會收到相同規則，既有詞彙替換表不再對「我們」作固定替換。校對服務不可用時保留原翻譯，不做機械替換。

## 對話保存與失效復原

手動建立 Render Web Service 時，也必須在 Disks 掛載 `/var/data`，並設定 `HAKKA_DATA_DIR=/var/data/hakkapen`。只有設定環境變數不會建立磁碟。未掛載時，重新部署可能清空對話紀錄；已遺失的紀錄無法由前端還原。

部署後檢查 `/healthz` 的 `dataVolumeMounted`：`true` 表示資料路徑位於獨立掛載磁碟，`false` 表示仍在容器暫存檔案系統。此檢查不會改變服務健康狀態。

前端遇到已不存在的對話會清除舊連結。若問題尚未被服務接受，會建立新對話並自動重送一次；一般網路錯誤不會觸發此重送。匿名身分 cookie 保存一年，同一瀏覽器可延續自己的歷史；清除 cookie 或使用不同瀏覽器仍會成為不同訪客。


## 附件路線圖版本

來源分級、候選、潤稿差異、事件匯出與社群覆核詳見 [實作與設定](sovereignty-implementation.md)。研究全文紀錄預設關閉，管理與匯出需另設 token。P2 外部服務與授權缺口詳列於該文件。

新版短句多候選翻譯須另設 `GOHAKKA_TRANSLATE_URL=https://gi.ouob.net` 與 `GOHAKKA_TRANSLATE_TOKEN`（infra JWT，與語音金鑰分開）。本機秘密不會隨 Git 推送至 Render；串接規則及驗證見 [新版翻譯](infra-translation.md)。

遠端知識庫模式、文件完整性及 embedding 檢查、專用 HakkaGPT profile 與 Render 所需設定，見 [遠端 RAGFlow](remote-ragflow.md)。啟用遠端模式前，需在 Render 設定 `RAGFLOW_API_KEY`；本機的金鑰不會隨 Git 部署。
