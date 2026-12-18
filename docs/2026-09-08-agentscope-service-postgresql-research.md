# AgentScope 2 Agent Service 與 PostgreSQL 遷移研究

研究日期：2026-09-08。範圍為 hakkaGPT 從 AgentScope 1.x／Runtime 遷移到 Python AgentScope 2 的 `agentscope.app` Agent Service；不將舊 Runtime 的 service 類別或另一個控制平台混為同一產品。本文件是研究結論，不是已實作的遷移 SPEC。

## 結論

可以開始遷移。先前「需要自行實作 V2 PostgreSQL StorageBase」的前提已改變：官方在 2026-07-23 發布的 v2.0.5 加入 SQLAlchemy storage；研究當日 GitHub latest release 為 v2.0.7.post1（2026-08-28）。正式類別名是 `AsyncSQLAlchemyStorage`，接受 `postgresql+asyncpg://...`，可保存 Agent Service 的資源與狀態。[1][2][3]

但不能只升級套件或更換 DATABASE_URL：目前程式使用 V1 Agent、訊息、壓縮記憶與 Runtime SSE；V2 改成不同的 service、state、schema 與聊天協定。PostgreSQL storage 的可用性已確認，hakkaGPT 的遷移相容性尚未經執行驗證。

## 專案現況（本次直接讀取）

| 責任 | 目前實作 | V2 遷移影響 |
| --- | --- | --- |
| 版本 | `uv.lock` 與本機環境均為 agentscope 1.0.19.post1、agentscope-runtime 1.1.5 | 需要獨立 V2 環境及 API 適配 |
| HTTP／SSE | `hakkagpt/app.py` 的 Runtime `AgentApp`、`POST /process`、`stream_printing_messages` | V2 送出與訂閱分離，前端或相容層需改寫 |
| Agent 實例 | `runtime/session_agent_manager.py` 管理 process-local cache、asyncio lock、TTL、資源清理 | 逐項交給 V2 service／workspace lifecycle；不可先假定全數能刪除 |
| 對話記憶 | `agents/factory.py` 的 `FixedSQLAlchemyMemory`，使用 PostgreSQL | 舊資料不會自動成為 V2 storage records |
| Agent checkpoint | `AgentFactory` 的 `JSONSession` 與 `load_session`／`save_session` | 需轉換到 V2 `AgentState`；既有儲存並非全部在 PostgreSQL |
| 壓縮 | `memory/sqlalchemy_memory.py` 預設排除 `compressed`、保留摘要語意 | 訊息與有效上下文須分別驗證，不能只搬歷史文字 |
| 歷史／Admin | `api/history.py`、`admin/src/lib/server/db-core.ts` 直接查 `users/session/message/message_mark` | SQL schema 與訊息格式相依，需要 adapter 或改查 V2 API |
| 標題／生命週期 | `titles/repository.py` 的 `session_metadata` | title core 可重用；持久層、成功活動時間與 soft delete 需適配 |

根目錄沒有 `SPEC.md`。已參照 `docs/superpowers/specs/2026-06-24-session-auto-title-design.md`、`2026-07-14-session-lifecycle-list-design.md` 及現有未追蹤的 `2026-08-30-sse-session-lifecycle-recovery-design.md`。原文件保持不變；其中延後自製 V2 PostgreSQL StorageBase 的決策背景已被上游新功能更新。

## V2 的責任分工

`agentscope.app.create_app` 分別要求 `storage`、`message_bus`、`workspace_manager`，三者各自有生命週期。[4]

- PostgreSQL／`AsyncSQLAlchemyStorage`：持久化 agents、sessions、messages、credentials、schedules 等資源。Session record 包含 config 與 AgentState。[3][5][6]
- MessageBus：session 鎖、事件緩衝／重播、佇列與訊號。正式多程序部署選 RedisMessageBus；InMemoryMessageBus 適用單程序驗證，不能提供跨程序共享。[4][7]
- WorkspaceManager：工作目錄、MCP 與執行資源。加入 PostgreSQL 不會自動消除 workspace 的檔案持久化需求。[4]

因此可以使用「PostgreSQL 保存業務資源、Redis 協調執行」。Redis 不必同時當主要 Storage，但 PostgreSQL 也沒有取代 MessageBus。

## 必須處理的相容邊界

### 1. PostgreSQL 支援不等於舊表相容

V2 SQL schema 使用 `sessions`、`messages` 等表，records 以關聯欄位與 JSON payload 保存；現有 V1 使用 `session`、`message` 等表。V2 的 Alembic migration 管理 V2 自己的 schema，不能視為 V1 訊息／JSON checkpoint 搬遷器。[3][5]

建議在同一 PostgreSQL 伺服器建立獨立 V2 database，先以人工構造資料驗證。搬遷契約至少涵蓋 user/session 身分、新增 agent_id 的映射、訊息順序、thinking/tool call/result、壓縮摘要、有效上下文與標題。不能把 V1 Msg JSON 不經轉換直接當 V2 Msg。

### 2. 聊天協定已改變

v2.0.7.post1 的 `POST /chat/` 啟動背景工作並立即回傳；事件透過 `GET /sessions/{session_id}/stream?agent_id=...` 的長連線傳遞。中止使用 `POST /sessions/{session_id}/interrupt?agent_id=...`，回應 202。[8][9]

這適合改善「HTTP 連線與任務生命週期綁在一起」的現有問題，但不能直接宣稱解決 hakkaGPT 的 RUNNING／提前 EOF 問題。要重新定義完成、失敗、中止、重送與斷線後繼續執行的產品行為。上游 stream 可重播緩衝事件，但目前 router 沒有 Last-Event-ID cursor，不宜承諾斷線後不重複且不遺失。[9]

### 3. 標題與 soft delete 不完全相同

V2 的 display name 仍是 `SessionConfig.name`，可接既有框架無關的 title generator。V1 metadata 的 `updated_at` 定義為最近成功回覆時間，不能不經比對就映射成 V2 一般 record 更新時間。V2 SessionRecord 沒有現有 `deleted_at` 契約，DELETE 會刪除 session／messages；不能直接接到目前軟刪除語意。[6][9]

### 4. 身分驗證需要保留

V2 此版本的 `get_current_user_id` 直接讀取 `X-User-ID`，原始碼明示是暫時 header identity。[10] 對外接入時需要由 hakkaGPT 的認證邊界驗證請求、授權 user scope，並覆寫或忽略客戶端自行指定的身分 header，不能把新版預設值當成既有 JWT 驗證的替代品。

### 5. 正式 schema migration 要有單一執行者

`AsyncSQLAlchemyStorage` 預設 `create_tables=True`、`auto_migrate=False`。上游指出多副本同時 `auto_migrate=True` 可能競爭；正式部署應將 Alembic migration 放在獨立部署步驟。[3] 其 timestamp 採 naive UTC，與目前 timezone-aware API 的轉換也需驗證。

## 建議順序與驗收

1. 建立隔離 V2 service：固定 v2.0.7.post1，使用獨立 PostgreSQL database、Redis namespace／instance 與 workspace；驗證資源 CRUD、程序重啟後 session/state/message 可讀。
2. 接回客語 Agent：驗證 OpenRouter、搜尋、翻譯、RAGFlow MCP、壓縮與工具結果；把必要的建立／清理責任映射到 V2 公開接點。
3. 定義前端與相容層：選擇原生 V2 chat＋stream，或暫保留 `/process` facade。驗證正常終態、重疊送出、斷線重連、interrupt，以及跨 worker 身分／session 隔離。
4. 遷移歷史與 Admin：先用合成 fixture 驗證格式與數量，再制定實際搬遷及切回方式；保留既有 title、成功活動時間與 soft delete 契約。

我的判斷：目前值得啟動隔離遷移驗證，不必再為 PostgreSQL backend 等待或自行開發 StorageBase。主要工作已轉為 V1/V2 相容與資料遷移。這次僅研究，未升級依賴、啟動新服務或修改既有資料。

## 證據與限制

已完成：本機原碼／既有規格／uv.lock／本機安裝版本查核；Context7 文件查詢；GitHub 官方 release 與 v2.0.7.post1 原始碼交叉比對。Context7 命中的 V2 文件是 2.0.4，早於 SQL storage 發布，因此新能力以固定 release source 為準。

未執行（NOT_EXECUTED）：V2 真實 PostgreSQL integration、V1→V2 匯入、前端 SSE、跨 worker 競爭與 restart/reconnect 測試。本機版本查核不代表正在執行的容器版本已查核。

官方來源（均於研究當日讀取）：

1. [v2.0.5 release：SQLAlchemy storage](https://github.com/agentscope-ai/agentscope/releases/tag/v2.0.5)
2. [v2.0.7.post1 release](https://github.com/agentscope-ai/agentscope/releases/tag/v2.0.7.post1)
3. [AsyncSQLAlchemyStorage：PostgreSQL URL、生命週期及 migration](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/storage/_sql/_storage.py)
4. [create_app：storage、message_bus、workspace_manager](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/_app.py)
5. [V2 SQL tables](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/storage/_sql/_tables.py)
6. [SessionConfig／SessionRecord](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/storage/_model/_session.py)
7. [MessageBus implementations](https://github.com/agentscope-ai/agentscope/tree/v2.0.7.post1/src/agentscope/app/message_bus)
8. [Chat router](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/_router/_chat.py)
9. [Session router：stream、interrupt、DELETE](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/_router/_session.py)
10. [預設 user identity dependency](https://github.com/agentscope-ai/agentscope/blob/v2.0.7.post1/src/agentscope/app/deps.py)
