# HakkaPen / HakkaGPT

完整的客語查詢與書寫介面，可直接部署到 Render。

[Deploy to Render](https://render.com/deploy?repo=https://github.com/nokosii/hakkapen.git)

## 保留功能

- 查詢對話：熟語典優先，資料不足依序翻譯、最後網路搜尋。
- 自由寫字桌：草稿、全文潤稿、預覽、還原、複製與下載。
- 情境寫字桌：詞彙查詢、文句翻譯、語法查詢、造句、日常生活翻譯、文學創作、研究輔助、客家文史典故；預覽提示詞後帶入對話，確認後送出。
- AI 客語草稿：主題、關鍵字、四縣／海陸、篇幅、散文／故事／新詩、寫作對象與自訂語氣。
- Gemini 生成與潤稿；真實客語翻譯、客語朗讀與已查得熟語的詞義解釋。
- 新詩保留分行與分節；原稿不自動覆蓋。
- 內建唯一啟用的徐兆泉客語熟語典 7,665 筆索引。
- 客語朗讀產生完整音檔後可立即下載，支援四縣／海陸分別保存及長文音檔合併。
- 手機版、不同訪客的對話隔離、持久磁碟保存對話與翻譯留存。

## Render 設定

使用根目錄 `render.yaml`，填入伺服器環境變數 `GEMINI_API_KEY`、`HAKKA_TESTUI_API_KEY`、`GOHAKKA_TTS_TOKEN`。`HAKKA_LOCAL_API_KEY` 可由 Blueprint 產生；手動部署未設定時，程式會自動產生並保存在持久磁碟。

完整步驟與資料保存方式見 [Render 部署說明](docs/render-deployment.md)。Blueprint 使用可掛持久磁碟的付費服務與 1 GB 磁碟，建立前請在 Render 檢查費用。

## 驗證

GitHub Actions 執行後端測試、前端型別檢查、正式建置與 Render Docker 建置。本機另使用正式 Node build 與乾淨 Python 環境實測 Gemini、翻譯、潤稿、朗讀、優先知識庫、情境寫字桌及訪客隔離。

## 來源

本版本延續 [AIHakkaLab/hakkaGPT](https://github.com/AIHakkaLab/hakkaGPT) 與其 v2 前端套件，保留原始碼、文件與套件來源資訊；[原始專案說明](docs/upstream-readme.md) 另存於文件。此儲存庫是部署快照，不包含原始 Git 歷史、本機私人對話、API 金鑰或瀏覽器測試資料。
