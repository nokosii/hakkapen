# To-Do

## AgentScope V2 遷移與 Session 自動標題

狀態：核心架構已決定，實作仍待規劃。

- [ ] 決定 Session 自動標題的最終需求：在第一則 AI 回覆成功後，只根據第一則 user message 產生標題。
- [ ] 決定 V1／V2 相容策略：共用框架無關的 title service，V1 寫入 `session_metadata.title`，V2 同步到 `SessionConfig.name`。
- [x] 確認需要採用 AgentScope V2 Agent Service 提供的新功能。
- [x] 選定 V2 Agent Service 資料架構：自行實作 PostgreSQL `StorageBase`，並使用官方 `RedisMessageBus`。
  - PostgreSQL 是永久資料與唯一真相來源，保存 agent、credential、session、`AgentState`、message、schedule 等資料。
  - Redis 只負責 session lock、SSE replay、inbox、wakeup、background task registry 與跨 process 通知。
  - 第一階段不額外實作 PostgreSQL query cache；確認有實際瓶頸後再評估 cache-aside wrapper。
- [ ] 決定既有 V1 session、message 與 title 的遷移／唯讀保留方式。
- [ ] 設計 PostgreSQL schema、migration 與完整 `StorageBase` contract tests；V1、V2 schema 應分開以支援漸進遷移與回滾。
- [ ] 規劃 `ReActAgent`、`AgentApp /process` 到 V2 `Agent`、Agent Service `/chat` + session SSE stream 的遷移。
- [ ] 規劃 V2 的 authentication override、workspace isolation、tools／RagFlow MCP 與 compression 設定。
- [ ] 決定初期採單 instance，或等待／納入上游 multi-instance 修正後再水平擴展。
- [ ] 決策完成後，更新 [ADR 0012：Session 標題與生命週期](docs/adr/0012-session-titles-and-lifecycle-in-session-metadata.md)，再撰寫英文 implementation plan。

研究結論：AgentScope V2 沒有內建自動產生 session 標題，但提供可建立及更新的 `SessionConfig.name`；AgentScope 2.0 與 1.x 不相容，沒有自動遷移路徑。

### PostgreSQL Adapter 上游查核（2026-07-14）

- AgentScope 官方最新 release 是 `v2.0.4`；官方程式碼目前只有 `RedisStorage`，文件中的 `PostgresStorage` 仍是需要使用者自行實作的 placeholder。
- 已查詢官方主分支、storage 相關 commits、open／closed issues、PR，以及 GitHub 公開程式碼；目前沒有找到公開、可直接使用的 AgentScope V2 PostgreSQL `StorageBase` adapter。
- [Issue #1868](https://github.com/agentscope-ai/agentscope/issues/1868) 的 production 重現環境使用自製 `PostgresStorage + RedisMessageBus`，證明此架構實際可行，但該 adapter 沒有公開程式碼可直接參考。
- Multi-instance 部署目前仍有上游風險需要追蹤：
  - [Issue #1868](https://github.com/agentscope-ai/agentscope/issues/1868)：多 instance wakeup 可能重複執行，HITL resume 甚至可能形成無限重試。
  - [PR #1870](https://github.com/agentscope-ai/agentscope/pull/1870)：避免空 wakeup 執行的部分修正，目前仍未合併且 CI 未全數通過。
  - [Issue #1722](https://github.com/agentscope-ai/agentscope/issues/1722)：官方的 multi-process／distributed deployment 設計仍在進行中。
  - [PR #1993](https://github.com/agentscope-ai/agentscope/pull/1993)：允許停用每個 API worker 內建 scheduler，目前仍未合併。
