# hakkaGPT V2 串接指南（給前端與產品後端）

這份指南說明怎麼把 hakkaGPT V2 助理接進你的產品：文字對話、斷線恢復、排隊與停止、語音模式。每個端點的欄位、狀態碼與錯誤碼以閘道器的 OpenAPI 為準（`/docs` 是 Swagger 畫面，`/openapi.json` 是原始文件）；這份指南補 OpenAPI 表達不了的部分：流程、順序、斷線怎麼辦、語音房間裡發生什麼。

用戶端套件是 [`@aihakkalab/agent-client`](https://github.com/AIHakkaLab/agent-kits/tree/main/packages/agent-client)（原始碼在 AIHakkaLab/agent-kits 的 `packages/agent-client/`）：整套文字與語音協定的 TypeScript 套件，不依賴任何框架（只用標準 Web API 與 `livekit-client`），放在 GitHub Packages、只有 AIHakkaLab 組織成員能安裝。本指南裡的規則它都已經做好，建議直接安裝到你的專案（見[第 10 節](#10-在-nextjs-安裝用戶端套件)），自己只寫畫面。

> 本文所有金鑰、權杖、ID、網址都是假值，只示範格式。文中連到的路徑都在 hakkaGPT 的 Git 儲存庫裡，套件原始碼在 agent-kits 儲存庫裡；只安裝了套件、看不到儲存庫時，需要的內容（例如轉送路由）本文都已直接附上。

## 目錄

1. [整體架構與網址](#1-整體架構與網址)
2. [權杖：取得、更新、撤銷](#2-權杖取得更新撤銷)
3. [對話（Session）與腔調](#3-對話session與腔調)
4. [文字對話完整流程與串流事件](#4-文字對話完整流程與串流事件)
5. [斷線恢復](#5-斷線恢復)
6. [排隊、插隊、停止](#6-排隊插隊停止)
7. [歷史訊息與時間（一律 UTC）](#7-歷史訊息與時間一律-utc)
8. [錯誤格式與錯誤碼](#8-錯誤格式與錯誤碼)
9. [語音模式](#9-語音模式)
10. [在 Next.js 安裝用戶端套件](#10-在-nextjs-安裝用戶端套件)
11. [上線前檢查清單](#11-上線前檢查清單)

---

## 1. 整體架構與網址

```text
使用者瀏覽器 ──(短效權杖)──▶ 你的網域 /api/v2/assistant/*  ──▶ hakkaGPT 閘道器
      │                                ▲
      │                    你的伺服器 ──(API 金鑰)──▶ 閘道器 /api/v2/auth/*（換權杖、登出撤銷）
      │
      └──(語音通行證)──▶ LiveKit 語音房間（wss://…），hakkaGPT 語音助理也在房間裡
```

- **閘道器**是唯一對外的 V2 服務。所有路徑在 `/api/v2/` 底下；`GET /health` 回 `{"status":"ok"}` 或 `{"status":"degraded"}`（永遠是 200，要讀 `status`）。
- **API 金鑰**（格式 `hkg_…`）由 hakkaGPT 管理者發給你，只能放在你的伺服器，絕不能送到瀏覽器。
- **短效使用者權杖**（格式 `hkt_…`）由你的伺服器用 API 金鑰換來，交給瀏覽器用。
- **閘道器沒有開 CORS**：瀏覽器不能跨網域直接呼叫它。請讓瀏覽器呼叫你自己網域的 `/api/v2/assistant/*`，再由你的反向代理（nginx 等）或 Next.js 路由轉給閘道器（[第 10 節](#10-在-nextjs-安裝用戶端套件)）。LiveKit 語音連線不受影響，瀏覽器直接連通行證裡的 `url`。
- 對外測試站：`https://hakka-v2-test.ouob.net`（正式憑證）。串接時你的伺服器打這個網址的 `/api/v2/*`，瀏覽器的語音連線用通行證裡的 `url`（同一個網域）；API 文件在 `https://hakka-v2-test.ouob.net/docs`，要先登入測試站（帳號由 hakkaGPT 管理者提供）。這是測試站，不是正式服務。
- 本機測試站：`https://localhost:25400`（自簽憑證），API 文件在 `https://localhost:25400/docs`。測試站有自己的登入（#19）：API 文件、測試前端與監控後台要先登入測試站；`/api/v2/*` 與語音連線（`/rtc`、語音媒體埠）不限來源 IP，只看 API 金鑰、權杖或語音通行證；測試前端、API 文件與監控後台只開放台灣的連線。

## 2. 權杖：取得、更新、撤銷

### 2.1 使用者 ID

每個請求都代表一位使用者，ID 由你的產品決定（例如會員編號）：1–128 個字元，只能是英數字與 `._:@-`，第一個字元要是英數字。同一位使用者只看得到自己的對話；別人的對話一律回 `404 session_not_found`，跟不存在一樣。

### 2.2 在你的伺服器換權杖

```http
POST /api/v2/auth/tokens
Authorization: Bearer hkg_example_api_key
X-User-ID: user-42
```

```json
201
{"token": "hkt_EXAMPLE-not-a-real-token", "token_type": "Bearer", "user_id": "user-42",
 "expires_at": "2026-11-18T08:15:00Z", "expires_in": 900}
```

- 權杖只代表這一位使用者，預設 15 分鐘（`expires_in` 秒）後失效。
- 只把 `token` 與 `expires_at` 交給瀏覽器。瀏覽器呼叫時帶 `Authorization: Bearer hkt_…`，**不要**帶 `X-User-ID`（帶了別人的 ID 會讓權杖被拒）。
- 這個端點只收 API 金鑰；用權杖呼叫會得到 `401 invalid_api_key`。
- 你的伺服器也可以直接用 API 金鑰加 `X-User-ID` 呼叫所有 `/api/v2/assistant/*` 端點（例如伺服器端批次作業）。

Next.js Route Handler 範例（`app/api/hakka-token/route.ts`，`getCurrentUserId` 換成你自己的登入檢查）：

```ts
import { NextResponse } from 'next/server';
import { getCurrentUserId } from '@/lib/auth'; // 你自己的登入機制

export async function POST() {
	const userId = await getCurrentUserId();
	if (!userId) return NextResponse.json({ error: 'not_logged_in' }, { status: 401 });
	const response = await fetch(`${process.env.HAKKA_GATEWAY_URL}/api/v2/auth/tokens`, {
		method: 'POST',
		headers: { Authorization: `Bearer ${process.env.HAKKA_API_KEY}`, 'X-User-ID': userId },
		cache: 'no-store'
	});
	if (!response.ok) return NextResponse.json({ error: 'token_unavailable' }, { status: 502 });
	const { token, expires_at } = await response.json();
	return NextResponse.json({ token, expires_at }, { headers: { 'Cache-Control': 'no-store' } });
}
```

### 2.3 更新

權杖不能延長，只能重換：在 `expires_at` 前再呼叫一次 `POST /api/v2/auth/tokens`。舊權杖在到期或被撤銷前都還能用。用戶端套件的 `tokenCache` 會在到期前 1 分鐘自動重換；任何請求收到 `401` 時，先換一次新權杖重試，**再收到 401** 就表示使用者已被撤銷（登出），請導回登入頁。重試是安全的：每個寫入都帶自己的冪等 ID（`request_id`、`command_id`），不會重複執行。

一個已經開著的串流不會因為權杖「到期」而中斷，只有下一個請求會被拒。

### 2.4 登出時撤銷

使用者登出時，你的伺服器呼叫：

```http
POST /api/v2/auth/users/revoke
Authorization: Bearer hkg_example_api_key
X-User-ID: user-42
```

```json
200
{"user_id": "user-42", "revoked_at": "2026-11-18T08:15:00Z"}
```

效果：這位使用者到目前為止拿到的所有權杖，下一個請求起都回 `401 invalid_token`；他開著的文字串流 5 秒內結束（沒有 `final`），語音房間 10 秒內關閉；撤銷前發出的語音通行證也不能再用。之後重新換的權杖可以正常使用。

API 金鑰外洩或停用時，請 hakkaGPT 管理者撤銷那把金鑰：它和它換出的所有權杖都立刻失效。

## 3. 對話（Session）與腔調

| 動作 | 端點 | 說明 |
| --- | --- | --- |
| 建立 | `POST /api/v2/assistant/sessions`，body 可省略或 `{"dialect": "hailu"}` | 回 `201 {"session_id": "…", "dialect": "sixian"}`。 |
| 列出 | `GET /api/v2/assistant/sessions` | 最近有回覆的排最前面。`title` 在第一次成功回覆後自動產生，之前是 `null`。 |
| 改腔調 | `PATCH /api/v2/assistant/sessions/{session_id}`，`{"dialect": "hailu"}` | 從這個對話的**下一則**訊息起生效；正在寫的回覆維持舊腔調。 |
| 刪除 | `DELETE /api/v2/assistant/sessions/{session_id}` | 回 204。之後對它的任何呼叫都是 404，開著的串流結束（沒有 `final`）。正在跑的回答不會被停止，還在排隊的訊息永遠不會被回答。 |
| 歷史 | `GET /api/v2/assistant/sessions/{session_id}/messages?limit=50&cursor=…` | 見[第 7 節](#7-歷史訊息與時間一律-utc)。 |

**腔調**（`dialect`）：`sixian`（四縣，預設）或 `hailu`（海陸）。客語翻譯與客語語音都用它。使用者也可以直接跟助理說「改用海陸腔」，助理會自己改，同樣從下一則起生效；所以畫面上的腔調顯示，請在每輪結束後用你最後一次設定或重新讀取的值，不要假設它不變。

## 4. 文字對話完整流程與串流事件

### 4.1 送出訊息

```http
POST /api/v2/assistant/text/stream
Authorization: Bearer hkt_EXAMPLE-not-a-real-token
Content-Type: application/json
Accept: text/event-stream

{"request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d",
 "session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11",
 "text": "「你好」客語怎麼講？"}
```

- `request_id` 是**你自己產生的 UUID**（`crypto.randomUUID()`），每則訊息一個，送出前就要記下來。同一個 `request_id` 再送一次絕不會重跑，只會回 `sync_required`；拿它送別的內容或別的對話會是 `409 request_id_conflict`。
- `text` 1–32000 字，不能全是空白。
- 回應是 `text/event-stream`（SSE）。瀏覽器的 `EventSource` 不能送 POST 與標頭，請用 `fetch` 讀串流（用戶端套件的 `sse.ts` 的 `readFrames`）。

### 4.2 串流事件表

每個事件是一行 `event: <種類>`、一行 `data: <一個 JSON>`，再一個空行。

| `event:` | `data` 的型別（OpenAPI） | 意思 | 你要做的事 |
| --- | --- | --- | --- |
| `accepted` | `TextAcceptance` | 訊息已被收下並寫入資料庫。`status` 是 `queued`（排隊中）或 `running`。 | 記下 `accepted_seq`、`run_id`。`queued` **不是**完成。 |
| `event` | `StreamEventFrame` | 這則訊息的回答過程中的一個原生事件（`data.event`）。 | 把文字片段接起來顯示（見 4.3）。 |
| `final` | `TextAcceptance` | 這一輪結束，`status` 是結果。 | 停止顯示「回答中」，重新讀歷史（見 4.4）。 |
| `sync_required` | `TextAcceptance` | 現場文字拿不到了（重送了同一個 `request_id`，或串流落後太多）。 | 丟掉現場文字，讀狀態直到結束，再重讀歷史（見[第 5 節](#5-斷線恢復)）。 |

另外每秒至少會有一行註解 `: keepalive`（以 `:` 開頭），直接略過；它的用途是讓你判斷連線還活著：**超過 15 秒什麼都沒收到，就當作斷線**。

**順序保證**：一個串流一定是下面其中一種，結尾的事件之後串流就結束：

1. `accepted` → 零或多個 `event` → `final`：正常完成。
2. `accepted` → 零或多個 `event` → `sync_required`：串流中途落後太多，現場文字不再完整，照 `sync_required` 處理。
3. 只有一個 `sync_required`：重送了已收過的 `request_id`，或重新跟上時現場文字已無法重播。
4. 只有一個 `final`：重新跟上（第 5 節）一則已經結束的訊息。

`accepted` 最多一個，而且一定在最前面；`final` 與 `sync_required` 不會同時出現。

串流也可能在 `final` 前就結束（網路中斷、使用者被撤銷、對話被刪除、伺服器重啟）。**只有 `final` 或讀到的最終狀態才代表一輪結束**，其他情況一律走[斷線恢復](#5-斷線恢復)。

`TextAcceptance` 的主要欄位：

| 欄位 | 意思 |
| --- | --- |
| `request_id`, `session_id` | 你送的值。 |
| `accepted_seq` | 這則訊息在對話內的收件順序，從 1 起。 |
| `run_id` | 回答它的執行 ID；排隊時是 `null`，開始跑才有。停止時要用它。 |
| `status` | `queued`、`running`（未結束）；`completed`、`cancelled`、`failed`、`interrupted`（最終，之後不再改變）。 |
| `reply` | 完整回覆文字，只有 `completed` 才有。 |
| `units` | 客語語音輪的回覆分段（見[第 9 節](#96-客語回覆與此段為華語)）；其他情況是 `null`。 |
| `active_run_id` | 排隊時，對話裡正在跑的那個 `run_id`（插隊時用）。 |

最終狀態的意思：

| `status` | 意思 | 建議顯示 |
| --- | --- | --- |
| `completed` | 回答完成。 | 正常顯示。 |
| `cancelled` | **確定**被停止（使用者按停止、或被插隊）。 | 「已停止」。 |
| `failed` | 助理沒辦法回答。 | 「回答失敗，請再試一次」。 |
| `interrupted` | 結果不明（例如服務重啟）。 | 「回答中斷」，並重讀歷史，已寫入的部分以歷史為準。 |

### 4.3 把事件組成回覆文字

`event` 的 `data.event` 是 AgentScope 原生事件，`type` 是大寫（每一種都有自己的資料模型、欄位說明與範例，見 OpenAPI 的 `StreamEventFrame.event`，例如 `ReplyStartEvent`、`TextBlockDeltaEvent`；下表以外的型別顯示時可忽略）：

| `type` | 用途 |
| --- | --- |
| `REPLY_START` / `REPLY_END` | 一段回覆開始／結束。**`REPLY_END` 不代表這一輪結束**，只看 `final`。 |
| `TEXT_BLOCK_START` / `TEXT_BLOCK_DELTA` / `TEXT_BLOCK_END` | 文字區塊。`TEXT_BLOCK_DELTA` 的 `delta` 是新增的文字。 |
| `TOOL_CALL_START` / `TOOL_CALL_DELTA` / `TOOL_CALL_END` | 助理呼叫一個工具（翻譯、查詢）。`tool_call_id` 認是哪一次呼叫，`tool_call_name` 是工具名（只有兩個 `START` 事件帶，`DELTA`、`END`、結果內容與 `TOOL_RESULT_END` 都沒有）。`TOOL_CALL_DELTA` 的 `delta` 是**參數**（一段 JSON 文字）的新增片段，要接起來；`END` 表示參數到齊。 |
| `TOOL_RESULT_START` / `TOOL_RESULT_TEXT_DELTA` / `TOOL_RESULT_DATA_DELTA` / `TOOL_RESULT_END` | 工具的結果。`START` 在工具開始執行時送，這時還沒有內容。`TOOL_RESULT_TEXT_DELTA` 的 `delta` 是**結果文字**的新增片段，要接起來。`TOOL_RESULT_DATA_DELTA` 是圖片等非文字內容，用戶端套件不顯示，只記「這個結果還有內容，歷史有」。`TOOL_RESULT_END` 的 `state` 是結果：`success`、`error`、`interrupted`、`denied`（其他值當成未確認）。 |
| `REPLY_NOTICE` | 提示，例如客語語音輪的 `kind: "translation_unavailable"`。 |

規則：

- 只在同一個 `reply_id` + `block_id` 裡接 `delta`；字詞重複是正常的，不要去重。
- 太大的事件會省略最大的欄位，列在 `truncated.omitted`；完整內容以歷史為準。
- 工具事件一樣只看 `tool_call_id`，不要用工具名或到達順序配對；同一個 `tool_call_id` 的參數與結果接在同一張卡片。
- 事件可能不照 `START` 先到的順序：`TOOL_CALL_DELTA`、`TOOL_RESULT_TEXT_DELTA` 比 `TOOL_CALL_START` 先收到時，先用 `tool_call_id` 建卡片（名稱先空著），收到 `START` 再補名稱。
- 參數或結果文字被省略時（`truncated.omitted` 含 `delta`），那張卡片要明白標示「內容較大，答完後補上」，不要顯示成空白；歷史載入後就有完整內容。
- 用戶端套件的 `live.ts`（`applyEvent`）就是這套組字規則，工具卡片的欄位是 `arguments`、`argumentsComplete`、`result`、`resultComplete`、`state` 與兩個 `*Truncated` 旗標。
- 工具的參數與結果多半是 JSON，直接顯示很難讀：用戶端套件的 `yaml.ts`（`formatToolData`）把完整的 JSON 物件或陣列轉成 YAML（中文不轉義、多行文字用區塊寫法）；還在傳送中的參數、純文字結果則照原樣顯示。歷史裡工具結果是內容區塊的清單，只取其中的文字，與現場一致。

### 4.4 結束後

收到 `final` 之後重新讀歷史的最新一頁，用歷史裡的訊息**取代**你畫面上的現場文字。現場文字只是暫時的，歷史才是正式紀錄（工具內容、客語分段都以歷史為準）。

### 4.5 一次只開一個串流

瀏覽器對同一主機在 HTTP/1.1 下大約只能同時開 6 條連線。訊息被收下時若是 `queued`，伺服器會保持串流（只送 keepalive）直到輪到它；用戶端套件的做法是先關掉這條串流，等 `GET …/pending` 顯示它變成 `running` 再重新跟上（[第 5 節](#5-斷線恢復)的 re-follow），這樣同時只佔一條連線。

## 5. 斷線恢復

只要串流在 `final` 前結束（或 15 秒沒收到任何東西），就照這個順序處理。**`request_id` 要一直留著**，重新整理頁面後也要能拿回來（例如存在 `sessionStorage` 或從 `pending` 讀回）。

1. **還沒收到 `accepted` 就斷了**：不知道伺服器有沒有收到。用**同一個** `request_id` 重送 `POST /text/stream`。若已收過，只會得到 `sync_required`，不會重跑。
2. **已收到 `accepted`**：重新跟上這則訊息：
   ```http
   GET /api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream
   ```
   - 還沒結束：先送 `accepted`，再**從頭重播**目前為止所有現場文字，接著繼續。所以重新跟上前，先把畫面上的現場文字清掉。
   - 已經結束：只送一個 `final`。
   - 現場文字已無法完整重播：只送 `sync_required`。
3. **收到 `sync_required`，或重新跟上一直失敗**（用戶端套件是 6 次）：改成輪詢狀態
   ```http
   GET /api/v2/assistant/sessions/{session_id}/requests/{request_id}
   ```
   直到 `status` 是最終狀態（用戶端套件間隔約 1 秒），然後重讀歷史。
4. 想知道對話裡還有哪些訊息沒結束（例如重新整理頁面後）：`GET /api/v2/assistant/sessions/{session_id}/pending` 會列出正在跑與排隊中的**文字**訊息（依收件順序），對每一則照第 2 步跟上。語音輪不會出現在這裡；重新整理後還在跑的語音輪，等它結束後重讀歷史就會看到（`active_run_id` 不是 `null` 表示對話裡還有回答在跑）。

瀏覽器的 `offline` 事件發生時可以直接中斷所有串流、走上面的流程（用戶端套件的 `chat.dropConnections()`）。

## 6. 排隊、插隊、停止

一個對話同時只回答一則訊息。回答進行中再送的訊息會排隊（`accepted` 的 `status: "queued"`），每個對話預設最多排 5 則，再送會得到 `429 pending_input_limit`（用同一個 `request_id` 稍後重送即可）。

**看佇列**：`GET /api/v2/assistant/sessions/{session_id}/pending`

```json
{"requests": [
   {"request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d", "accepted_seq": 3, "text": "「你好」客語怎麼講？", "status": "running", "run_id": "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908"},
   {"request_id": "7d6c5b4a-3f2e-4d1c-8b0a-9f8e7d6c5b4a", "accepted_seq": 4, "text": "那「謝謝」呢？", "status": "queued", "run_id": null}],
 "active_run_id": "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908"}
```

**停止目前的回答**：

```http
POST /api/v2/assistant/text/cancel
{"session_id": "8f14e45f-…", "command_id": "<新的 UUID>", "expected_run_id": "<正在跑的 run_id>"}
```

| 回應 `status` | 意思 |
| --- | --- |
| `accepted` | 停止**進行中**，還沒停好。 |
| `already_stopping` | 之前已經有人要求停止。 |
| `already_ended` | 那個回答已經自己結束了，結果以它自己的為準。 |
| `stale` | 這個對話裡沒有這個 `run_id`，或它已不是你看到的那次執行（例如服務重啟後被接手）。請重讀佇列。 |

**只有那則訊息的最終狀態是 `cancelled`（從 `final` 或狀態讀到）才能顯示「已停止」**；`accepted` 只代表正在停。停好之後，排隊中的下一則自動開始。

**插隊**（讓某則排隊訊息下一個被回答）：

```http
POST /api/v2/assistant/text/promote
{"session_id": "8f14e45f-…", "request_id": "<排隊中的 request_id>", "command_id": "<新的 UUID>",
 "expected_run_id": "<你看到的 active_run_id，沒有在跑就省略>"}
```

| 回應 `status` | 意思 |
| --- | --- |
| `accepted` | 正在停掉目前的回答（它會變成 `cancelled`），這則下一個。 |
| `already_stopping` | 目前的回答本來就在停，這則下一個。 |
| `promoted` | 本來就沒有在跑的，這則下一個。 |
| `stale` | 正在跑的已經不是 `expected_run_id`，什麼都沒改；請重讀佇列。 |
| `dispatching` / `running` / `terminal` | 這則已經離開佇列了。 |

`command_id` 也是你自己產生的 UUID，每個停止或插隊動作一個；重送同一個不會重複執行，拿去用在別的動作是 `409 command_id_conflict`。只有排隊中的**文字**訊息能插隊，其他是 `409 request_not_promotable`。

**`cancelled` 與 `interrupted` 的差別**：`cancelled` 是確定被停止（使用者的動作）；`interrupted` 是結果不明（例如服務重啟、語音片段沒變成一輪），請重讀歷史，以歷史為準。

## 7. 歷史訊息與時間（一律 UTC）

```http
GET /api/v2/assistant/sessions/{session_id}/messages?limit=50
```

回應：

```json
{"items": [
   {"id": "msg-1", "name": "user", "role": "user", "created_at": "2026-11-18T08:30:00.120",
    "content": [{"type": "text", "text": "「你好」客語怎麼講？"}]},
   {"id": "msg-2", "name": "hakkaGPT", "role": "assistant", "created_at": "2026-11-18T08:30:02.480",
    "finished_reason": "completed", "content": [{"type": "text", "text": "客語講「你好」……"}]}],
 "next_cursor": "as1.EXAMPLE", "has_more": true}
```

- 訊息在 `items` 裡。第一頁是**最新**的一頁，頁內由舊到新。`has_more` 為 true 時，把 `next_cursor` 當 `cursor` 傳入讀更舊的一頁。`limit` 1–100。
- 每則訊息有 `id`、`role`（`user` 或 `assistant`）、`name`、`created_at`、`content`（區塊列表），也可能有其他 AgentScope 欄位（例如 `finished_at`，區塊裡也有自己的 `created_at`）；畫面上的訊息時間請用**訊息本身**的 `created_at`，其他欄位可以忽略。區塊 `type`：`text`（顯示它的 `text`）、`thinking`、`tool_call`、`tool_result`、`hint`（給模型的註記，**不要顯示**）。助理訊息有 `finished_reason`（`completed`、`interrupted`、`error`…）。
- 客語語音輪的助理訊息另有 `units`，有 `label` 的分段要顯示標記（見[第 9.6 節](#96-客語回覆與此段為華語)）。

**時間：API 裡所有時間都是 UTC，由前端轉成台灣時間（Asia/Taipei）顯示。**

- 大部分欄位帶時區，例如 `expires_at`、`created_at`、`activity_at` 是 `"2026-11-18T08:30:00Z"`。
- **歷史訊息的 `created_at` 不帶時區**（例如 `"2026-11-18T08:30:00.120"`），它也是 UTC。直接丟給 `new Date()` 會被當成本地時間，**一定要先補 `Z`**：

```ts
const asUtc = (value: string) => (/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
const taipei = new Intl.DateTimeFormat('zh-TW', {
	timeZone: 'Asia/Taipei', dateStyle: 'medium', timeStyle: 'short'
});
taipei.format(new Date(asUtc(message.created_at))); // 2026-11-18T08:30:00.120 → 2026年11月18日 下午4:30
```

伺服器端（Next.js 的 Server Component）同樣要指定 `timeZone: 'Asia/Taipei'`，不要依賴主機時區。

## 8. 錯誤格式與錯誤碼

所有錯誤都是同一個形狀：固定的錯誤碼加一句話。

```json
{"error": "session_not_found", "message": "The session was not found."}
```

請用 `error` 判斷，`message` 只供除錯，不要直接顯示給使用者（請自己寫中文文案）。回應標頭 `X-Request-Id` 是這個請求的追蹤碼，回報問題時附上它。每個端點會回哪些錯誤碼，OpenAPI 裡每個狀態碼都有列出並附範例。

| HTTP | `error` | 什麼時候 | 建議處理 |
| --- | --- | --- | --- |
| 400 | `invalid_user_id` | 用 API 金鑰但沒帶或帶了不合格的 `X-User-ID`。 | 你的伺服器的錯，修程式。 |
| 401 | `invalid_api_key` | 沒帶憑證，或 API 金鑰不存在／已撤銷。 | 檢查伺服器設定。 |
| 401 | `invalid_token` | 權杖過期、使用者或金鑰已撤銷、或 `X-User-ID` 不是權杖的使用者。 | 換一次新權杖重試；再 401 就導回登入。 |
| 403 | `admin_key_required` | 呼叫了管理者唯讀端點（`/api/v2/admin/*`）。你的金鑰不能用，也不需要用這些端點。 | 不要呼叫。 |
| 404 | `session_not_found` | 對話不存在、不是這位使用者的、或已刪除。 | 回到對話列表。 |
| 404 | `request_not_found` | 這個對話裡沒有這個 `request_id`。 | 從 `pending` 與歷史重建畫面。 |
| 404 | `not_found` | 路徑不存在。 | 修程式。 |
| 405 | `method_not_allowed` | 路徑存在，但不接受這個 HTTP 方法。 | 修程式。 |
| 409 | `request_id_conflict` | `request_id` 已用於別的訊息。 | 每則訊息產生新的 UUID。 |
| 409 | `command_id_conflict` | `command_id` 已用於別的動作。 | 每個動作產生新的 UUID。 |
| 409 | `request_not_promotable` | 要插隊的不是排隊中的文字訊息。 | 重讀佇列。 |
| 409 | `voice_conflict` | 放棄語音時，`request_id` 不是這個對話的語音片段。 | 修程式。 |
| 409 | `voice_recovery_pending` | 服務重啟結束了這個語音片段。 | 請使用者再說一次。 |
| 422 | `invalid_request` | body、路徑或查詢參數格式不對。 | 修程式。 |
| 422 | `invalid_history_cursor` | `cursor` 不是這個對話給的。 | 從第一頁重讀。 |
| 429 | `pending_input_limit` | 排隊訊息已滿（預設 5）。 | 稍後用同一個 `request_id` 重送。 |
| 503 | `agent_service_unavailable` | 助理或資料庫暫時連不上。 | 保留 ID 稍後重試，不會重複執行。 |
| 503 | `voice_unavailable` | 這個部署沒有設定語音。 | 隱藏語音按鈕。 |

憑證有問題時一律先回 401，不會透露 body 哪裡不對。

## 9. 語音模式

語音和文字共用同一個對話、同一個佇列、同一份歷史。使用者說的每一句話（語音片段）辨識後就成為對話裡的一輪，回覆會唸出來，也會像文字回覆一樣存在歷史裡。打字在通話中隨時可用，會排在正在回答的語音後面。

### 9.1 取得語音通行證

```http
POST /api/v2/assistant/voice/pass
Authorization: Bearer hkt_EXAMPLE-not-a-real-token
Content-Type: application/json

{"session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", "voice_language": "zh"}
```

```json
201
{"token": "eyJhbGciOiJIUzI1NiJ9.example.signature", "url": "wss://voice.example.test",
 "room": "hakka-user-42-8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11-1a2b3c4d",
 "session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", "voice_language": "zh",
 "expires_at": "2026-11-18T10:10:00Z"}
```

- `voice_language`：使用者一開始說的語言，`zh`（華語）、`hak`（客語）、`en`（英語）或 `auto`（每句自動判斷）。助理用使用者說的語言回答。
- 通行證只能給這位使用者、這個對話、一個**新**房間用，要在 `expires_at`（預設 10 分鐘）前加入。
- 每次開始通話都要拿新的通行證；結束的房間不要再加入。
- 對話不是這位使用者的：`404 session_not_found`；沒有設定語音：`503 voice_unavailable`。

### 9.2 加入 LiveKit 房間

用 [`livekit-client`](https://docs.livekit.io/reference/client-sdk-js/)：

```ts
import { Room, RoomEvent, Track } from 'livekit-client';

const room = new Room();
room.registerTextStreamHandler('hakkagpt.voice.events', async (reader, from) => {
	const sender = room.remoteParticipants.get(from.identity);
	if (!sender?.isAgent) return;                 // 只接受語音助理送的事件
	onVoiceEvent(JSON.parse(await reader.readAll()));
});
room.on(RoomEvent.TrackSubscribed, (track) => {
	if (track.kind === Track.Kind.Audio) document.body.appendChild(track.attach()); // 助理的聲音
});
await room.connect(pass.url, pass.token);
```

1. **先登記事件處理再連線**，才不會漏掉事件。通行證的 `url` 是 LiveKit 的 WebSocket 位址（測試站是 `wss://localhost:25400`，和 API 同一個位址）。
2. 加入後 hakkaGPT 語音助理也會進房間（`participant.isAgent === true`）。它的屬性 `lk.agent.state` 會依序變成 `initializing` → `listening`（之後還有 `thinking`、`speaking`）。**等到它是 `listening`（或 `thinking`、`speaking`）再開麥克風**：`await room.localParticipant.setMicrophoneEnabled(true)`，否則開頭的話會被吃掉。用 `RoomEvent.ParticipantAttributesChanged`、`ParticipantConnected` 追這個屬性。
3. 開麥克風需要使用者在頁面上的點擊，且頁面要是 `https` 或 `localhost`。
4. 瀏覽器擋自動播放時（`room.canPlaybackAudio === false`、`RoomEvent.AudioPlaybackStatusChanged`），請在下一次點擊時呼叫 `room.startAudio()`。
5. 關麥克風：`setMicrophoneEnabled(false)`；離開：`room.disconnect()`。網路短暫中斷時 LiveKit 會自己重連（`Reconnecting` / `Reconnected`）；`Disconnected` 後房間就結束了，要再通話就重新拿通行證。
6. 一句話何時算說完，由語音助理偵測到一段靜音決定；使用者一直出聲（或背景一直有人聲）就不會結束。

**不用真人自動測語音**（例如 CI 或本機自測）：用無頭 Chromium 載入一個用 `livekit-client` 的頁面，加上參數 `--use-fake-ui-for-media-stream --use-fake-device-for-media-stream --use-file-for-fake-audio-capture=<檔案.wav>` 把 WAV 當麥克風。注意：

- Chromium 會**重複播放**這個檔案、中間沒有空檔，所以 WAV 結尾要補上夠長的靜音（建議 10 秒以上），否則語音助理永遠等不到「說完」。
- 測試站是自簽憑證：Chromium 加 `--ignore-certificate-errors`（只用在測試）。實測 Python 版 LiveKit SDK 會拒絕這張自簽憑證（`CaUsedAsEndEntity`），且找不到略過的設定，所以自動測試請用瀏覽器。
- 原生 SDK 辨認語音助理的方式是參與者的 `kind` 為 agent（瀏覽器版是 `isAgent`）。

### 9.3 房間事件（資料主題 `hakkagpt.voice.events`）

語音助理用 LiveKit 的 text stream（`send_text`，主題 `hakkagpt.voice.events`）送 JSON，每個事件一則。和某句話有關的事件都帶那句話的 `request_id`（與文字訊息同一套 ID），並帶該輪當下的狀態欄位（`session_id`、`accepted_seq`、`run_id`、`status`、`reply`、`units`、`active_run_id`、`failure`，意思同 `TextAcceptance`），還有一個 `tts_eligible`（語音助理自己判斷要不要唸用的，前端可忽略）。

- 還沒辨識出文字的語句，`status` 是 `queued`、`run_id` 是 `null`（意思是「等文字」，不是排在文字佇列裡）；`final_transcript` 時才有 `run_id`。
- 一句話若沒有變成一輪（辨識失敗、被放棄、逾時），它會以 `interrupted` 結束、`failure` 說明原因，**不會出現在歷史裡**，也不會有 `final_transcript`。

| `type` | 什麼時候 | 重要欄位 | 你要做的事 |
| --- | --- | --- | --- |
| `start_of_speech` | 偵測到使用者開始說話。 | `request_id` | 顯示「聽到了」；記下 `request_id`（放棄時要用）。 |
| `end_of_speech` | 這句話說完。 | `request_id` | 顯示「辨識中」。辨識成空白時不會有下一個事件，請在下一輪回覆開始或約 20 秒後清掉「辨識中」。 |
| `final_transcript` | 辨識完成，這句話成為對話的一輪。 | `request_id`、`text`、`language`、`run_id` | 顯示使用者說的話；接著用 `GET …/requests/{request_id}/stream` 跟上這一輪的回覆文字（同第 4、5 節）。 |
| `reply_unit` | 客語輪的一個回覆分段開始唸。 | `request_id`、`index`、`language`、`dialect`、`text`、`label` | 字幕；有 `label` 就顯示「此段為華語」。 |
| `reply_finished` | 這一輪的回覆**文字**已確定（這時通常還沒唸完，甚至還沒開始唸）。 | `request_id`、`status`、`reply`、`units` | 可以拿來更新字幕，但**不保證一定會送**：回覆的現場文字中斷或不能唸時就不會有。一輪是否結束，請以跟上的文字串流的 `final` 或狀態為準，再重讀歷史。 |
| `voice_error` | 語音出錯。 | `kind`、可能有 `status`、`request_id` | 見 9.7。 |
| `voice_idle_timeout` | 麥克風關著且沒有在播放，閒置 15 分鐘，房間將關閉。 | `idle_seconds` | 顯示「通話已結束」。 |

用戶端套件把 `final_transcript` 交給聊天控制器（`chat`），所以語音輪的回覆和打字的一樣出現在 `turns`、結束後進歷史：字幕與歷史是同一份文字。

### 9.4 中途切換語言（RPC）

對語音助理參與者呼叫 RPC `hakkagpt.voice.set_language`：

```ts
const answer = JSON.parse(await room.localParticipant.performRpc({
	destinationIdentity: agent.identity,
	method: 'hakkagpt.voice.set_language',
	payload: JSON.stringify({ language: 'hak', seq: 2 }),   // seq 每次都要比上一次大
	responseTimeout: 5000
}));
// answer: {"language": "hak", "seq": 2, "applied": true}
```

- 只有 `seq` 比目前大的才會套用，從**下一句**開始生效。回答一律是助理目前的 `{language, seq, applied}`；若 `language` 不是你最後選的，再送一次。
- 助理還沒準備好（RPC 錯誤碼 1401、1501）時，稍等幾百毫秒重送；非房間使用者送的回 2403，格式錯誤回 2400。
- 一開始的語言用通行證的 `voice_language` 設定，不需要 RPC。

### 9.5 打斷（barge-in）

助理說話時使用者開口，語音助理會先暫停播放，等聽懂內容再決定：

- 只說「停」或「等」：一定停止這段回覆。
- 其他話只要不是下面三種，都會停止這段回覆，並成為下一輪：太短（去掉標點後少於 2 個字）、只有語助詞（嗯、喔、欸…）、或大部分是回覆本身從喇叭傳回來的回音。這三種會繼續播放。

房間裡沒有「被打斷」的專屬事件。判斷方式（用戶端套件做法）：回覆停止播放後 5 秒內，出現一組 `start_of_speech` 與 `end_of_speech` 相距不到 0.5 秒，就是打斷它的那句話。被打斷的那一輪結果通常是 `cancelled`。

### 9.6 客語回覆與「此段為華語」

使用者說客語（`hak`，或 `auto` 判斷為客語）時，助理先寫華語，服務端逐段翻成該對話腔調的客語再唸出來：

- 現場串流中，每個 `TEXT_BLOCK_DELTA` 是一個分段，帶 `unit`：`{index, language, dialect, label?}`。
- `language: "hak"` 是翻好的客語；`language: "zh"` 表示這段翻譯失敗，**保留華語、用華語唸**，並帶 `label: "此段為華語"`。第一個這種分段後會有一個 `REPLY_NOTICE`（`kind: "translation_unavailable"`）。
- 房間事件 `reply_unit` 是同樣的分段（字幕用）；`final`／狀態／`reply_finished` 的 `units` 是完整列表；歷史的助理訊息也有 `units`。
- **只要畫面上出現這段文字，就要顯示它的 `label`**（現場、字幕、歷史都一樣）。

### 9.7 語音錯誤

`voice_error` 的 `kind`：

| `kind` | 意思 | 建議顯示 |
| --- | --- | --- |
| `stt_unavailable` | 語音辨識服務失敗。 | 「沒聽清楚，請再說一次」。 |
| `stt_warming` | 辨識服務暖機中。 | 「語音服務準備中，請稍候再說」。 |
| `agent_service_unavailable` | 助理暫時連不上。這次語音連線通常會跟著結束（房間 `Disconnected`）。 | 「助理暫時無法回應」，讓使用者稍後重新開始通話（新通行證）。 |
| `tts_hakka_unavailable` | 客語語音合成失敗，這一輪剩下的部分不出聲（文字照常）。 | 「客語語音暫時無法播放，請看文字」。 |
| 其他（帶 `status`） | 服務拒絕，例如 `voice_pending_limit`（429，等待中的語句太多）。 | 「請稍候再說」。 |

另外，`POST /voice/pass` 的錯誤碼見[第 8 節](#8-錯誤格式與錯誤碼)；連不上 LiveKit、拿不到麥克風權限、RPC 失敗則是你這端的錯誤，用戶端套件分別回報為 `connect_failed`、`microphone_unavailable`、`language_not_applied`。

### 9.8 放棄一句話（voice abandon）

使用者在頁面上取消了一句還沒辨識完的話時，可以通知服務放棄它，讓排在後面的輸入不用等：

```http
POST /api/v2/assistant/voice/abandon
Authorization: Bearer hkt_EXAMPLE-not-a-real-token
Content-Type: application/json

{"session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", "request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d"}
```

```json
200
{"request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d", "session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11",
 "accepted_seq": 3, "status": "interrupted", "failure": "abandoned"}
```

- `request_id` 來自那句話的 `start_of_speech` 事件。
- 已經辨識完成（收過 `final_transcript`）的話不受影響，`failure` 是 `null`；要停止它的回答請用 `POST /text/cancel`。
- `failure`：`abandoned`（被放棄）、`failed`（辨識失敗）、`timeout`；`null` 表示它已成為正常的一輪。
- 錯誤：`404 session_not_found`／`request_not_found`、`409 voice_conflict`（不是這個對話的語音片段）、`409 voice_recovery_pending`（服務重啟已結束它）。
- 一般離開房間不需要呼叫：語音助理會自己收尾。用戶端套件沒有用到這個端點。

### 9.9 撤銷與語音

使用者被撤銷（登出）或 API 金鑰被撤銷時，他的語音房間 10 秒內被關閉（`Disconnected`），撤銷前拿到的通行證也不能再加入。

### 9.10 麥克風音量：「太小聲」用麥克風原本的音量判斷

**為什麼。** 語音助理會丟掉太小聲的一句話（最大聲的一小段不到 −50 dBFS 就當成雜音，不送辨識）。但瀏覽器預設會開麥克風的「自動增益」（autoGainControl），把小聲的聲音放大，語音助理自己收音時也會再放大一次；結果遠處的電視聲、竊竊私語、呼吸聲被放大後超過門檻，送去辨識，常被辨識成一整句沒人說過的話（例如「請不吝點贊 訂閱 轉發」）。所以改成：用戶端把自動增益關掉、告訴語音助理，語音助理就用**麥克風原本的音量**判斷太不太小聲。

**是否開啟由 hakkaGPT 的部署設定決定**（`HAKKAGPT_VOICE_RAW_LEVEL`，預設關）。關著的時候語音助理什麼都不公告，一切和以前一樣。

**1. 公告（語音助理 → 用戶端）。** 開啟時，語音助理參與者（`isAgent`）帶屬性：

| 屬性 | 值 |
| --- | --- |
| `agent_kits.audio_input` | `{"version": 1, "auto_gain_control": false}`（JSON 字串） |

- 有這個公告：開麥克風時把自動增益關掉，例如 `setMicrophoneEnabled(true, { autoGainControl: false, echoCancellation: true })`。回音消除請保持開著（打斷要靠它）。
- 沒有公告、還沒看到、解析不了或內容不是上面這個：照以前開麥克風（自動增益開著）。
- 公告以**現在的狀態**為準：助理加入時讀一次，之後每次 `RoomEvent.ParticipantAttributesChanged` 再讀。麥克風已經開著、但公告出現或消失（例如部署設定改了、換了一個助理），就重開麥克風（或重新套用設定），再回報一次。

**2. 回報（用戶端 → 語音助理）。** 有公告時，每次發布麥克風之後，對語音助理呼叫 RPC：

```ts
const track = room.localParticipant.getTrackPublication(Track.Source.Microphone);
const answer = JSON.parse(await room.localParticipant.performRpc({
	destinationIdentity: agent.identity,
	method: 'agent_kits.report_microphone',
	payload: JSON.stringify({
		version: 1,
		track_sid: track.trackSid,
		// 要填瀏覽器「實際」的設定，不是你要求的；瀏覽器沒說就填 true
		auto_gain_control: track.track.mediaStreamTrack.getSettings().autoGainControl ?? true
	}),
	responseTimeout: 5000
}));
// answer: {"version": 1, "track_sid": "TR_...", "raw_level": true}
```

- `raw_level: true` 表示語音助理接受：這支麥克風之後用原本的音量判斷。
- 回報只對那一個 `track_sid` 有效。重開麥克風、重新連線後重新發布、助理重新加入時，都要再回報一次。一位使用者只發布一支麥克風。
- 錯誤：非房間使用者送的回 2403，格式錯誤回 2400；沒開這功能的語音助理沒有這個方法（1400），照以前就好。助理還沒準備好（1401、1501）或逾時（1502）時，稍等幾百毫秒重送。
- **只在有公告時回報。**

**3. 用戶端套件 `@aihakkalab/agent-client` 0.2.0 以上會自動做完上面兩步**：有公告時用 `RAW_MICROPHONE`（自動增益關、回音消除開、雜訊抑制與人聲隔離關）開麥克風，每次發布後回報，公告出現或消失時換掉麥克風；結果放在 `VoiceState.micReport`（`trackSid`、`autoGainControl`、`rawLevel`）。沒有公告時和 0.1.0 完全一樣。升級見[第 10 節](#10-在-nextjs-安裝用戶端套件)。

**4. 自己寫用戶端、什麼都不做的話：行為和以前完全一樣。** 沒有回報（或回報自動增益開著）的麥克風，語音助理照舊放大、照舊用 −50 dBFS 判斷；只是遠處電視聲、低語這類小聲雜音，仍可能像以前一樣被辨識成字。

**門檻值與怎麼量的。** 回報為原始音量的麥克風：一句話最大聲的 32 毫秒（語音段裡）不到 **−50 dBFS** 就當「太小聲」丟掉、不送辨識；過了門檻的，在送辨識前放大到最大聲處約 **−20 dBFS**（只放大不縮小，也不會爆音）。這兩個值是 2026-12-11 在真的 LiveKit 房間、用真的 gohakka 辨識服務量出來的（voice-agent-kit 的 [raw-level 說明](https://github.com/AIHakkaLab/agent-kits/blob/main/packages/voice-agent-kit/docs/raw-level.md)，含量測方法與音檔來源）：

| 用戶端送出的音量 | 以前（自動增益） | 回報原始音量後 |
| --- | --- | --- |
| 5 段說話，約 −64 dBFS（低語） | 5 次辨識，全部辨識出字 | 0 次 |
| 9 種雜音，約 −55 dBFS | 1 次（遠處電視聲，辨識成一整句） | 0 次 |
| 7 段說話，約 −40 dBFS（小聲但清楚） | 7 次 | 7 次，字相同 |
| 7 段說話，原本音量（約 −11 dBFS） | 7 次 | 7 次，字相同 |

量法：把音檔調成「最大聲的 32 毫秒是某個 dBFS」（和語音助理判斷用的同一種量法），由用戶端直接送進房間，在辨識服務前面計算請求次數。語音助理量到的音量約比用戶端送出的低 0.5～3.5 dB（Opus 壓縮）。−48 dBFS 以上的說話都還辨識得到；−50 以下都當太小聲。

hakkaGPT 自己也照這個方式驗過一次（2026-12-11，測試前端在 Chromium 用假麥克風播音檔，經過 hakkaGPT 語音助理的實際設定，在辨識服務前面計數；每個音檔各開一個房間）：

| 用戶端送出的音量 | 改版前的語音助理 | 開啟後，`agent-client` 0.2.0 | 開啟後，不回報的用戶端（0.1.0） | 部署設定關閉 |
| --- | --- | --- | --- | --- |
| 華語、英語、客語問句各一，約 −64 dBFS（低語） | 3 次辨識，都出字 | 0 次、不出字（量到 −64.6～−67.3） | 3 次，都出字 | 3 次，都出字 |
| 遠處電視聲，約 −55 dBFS | 1 次，辨識成一整句 | 0 次（量到 −55.6，太小聲） | 1 次 | 1 次 |
| 白噪音、電扇、和弦、鍵盤、敲門，約 −55 dBFS | 0～1 次（敲門偶爾 1 次、沒出字） | 0 次 | 0 次 | 0 次 |
| 華語問句原本音量、華語 −40 dBFS、英語、客語 | 都辨識正確 | 都辨識正確、字相同 | — | 華語辨識正確 |
| 回覆播放中說「停」 | 打斷 | 打斷 | — | — |

測試程式是 `testui/e2e/raw-level.e2e.ts`（說明見 `testui/README.md`）。

**限制。**
- 語音助理相信回報：用戶端說關了、瀏覽器其實還在放大，就等於沒關。
- 很大聲的遠處人聲（電視開很大）仍會超過門檻、被辨識。
- 一句話說到一半才回報的，從下一句開始用新的判斷。

**除錯紀錄**（語音助理的日誌）：`voice_microphone_reported`（`track_sid`、`auto_gain_control`、`raw_level`）；被當太小聲丟掉的一句話，`voice_utterance_dropped` 會帶 `loudest_dbfs`，原始音量的另有 `raw_level: true` 與門檻 `min_loudest_dbfs`。不含說話內容。

### 9.11 辨識的三項規則：語言沿用、可信度丟棄、噪音門檻

語音助理用的語音套件（voice-agent-kit、gohakka-kit 0.5.0，#47）多了三項規則，**每項都有自己的部署設定**，由 hakkaGPT 部署時決定；用戶端不用改任何程式，房間事件與 RPC 都不變。任何一項關掉，那部分的行為就和改版前完全相同。

| 部署設定 | 預設 | 開著時 | 關掉時 |
| --- | --- | --- | --- |
| `HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE` | 開（`true`） | 語言選「自動」（`auto`）時，自動判斷語言超過 3 秒或失敗的那句，用**這次通話上一句已知的語言**辨識（手動選的語言，或自動判斷成功的語言）；還沒有已知語言時用華語 | 判斷逾時或失敗一律當華語 |
| `HAKKAGPT_VOICE_CONFIDENCE_DROP` | 開（`true`） | 辨識服務說「這句的每一段都很可能不是人在說話」時丟掉這句（規則見下表）：不出字幕、不送給助理 | 辨識出的字照常送出 |
| `HAKKAGPT_VOICE_NOISE_THRESHOLD` | 關（`false`） | 只對回報為原始音量的麥克風（9.10）：「太小聲」門檻隨環境噪音升高，為 −50 dBFS 與「環境噪音估計 + 9 dB」中較大者 | 門檻固定 −50 dBFS（9.10） |

**語言沿用的例子。** 自動判斷成功為客語 → 下一句判斷逾時 → 仍用客語模型辨識。客語自動成功 → 手動切英語 → 切回自動又逾時 → 用英語。靠沿用或預設決定的那句不會變成「已知語言」，所以連續逾時都用同一個語言；每次通話（新的房間）重新開始。

**可信度丟棄的規則。** 只看有文字的段；**每一段**的分數都嚴格超過門檻才丟整句，任何一段缺分數、分數是 `null` 或不合理的值就保留（寧可多出一句，也不誤丟真的說話）。辨識服務沒回傳 `segments`（舊版服務、客語 Zipformer 模型）時一律保留，和改版前一樣。

| 語言 | 丟掉的條件 |
| --- | --- |
| 客語 | 每段 `no_speech_prob`（沒人講話的機率）> 0.6 |
| 華語 | 每段 `avg_logprob`（平均對數機率）< −1.5 |
| 英語 | 每段 `avg_logprob` < −1.0 |

這些門檻是 gohakka-kit 在真實模型上量出來的：在測試集上不誤丟任何正常說話、且至少多擋下一句幻覺字幕才開啟（量測數字見 gohakka-kit 的 [confidence 說明](https://github.com/AIHakkaLab/agent-kits/blob/main/packages/gohakka-kit/docs/confidence.md)）。被丟掉的一句話和其他被丟掉的話一樣：房間裡看得到 `start_of_speech`、`end_of_speech`，但沒有 `final_transcript`，也不會出現在歷史裡（9.3）。

**辨識服務回應的可信度欄位。** 語音助理是從 gohakka 辨識服務同步辨識（`POST /v1/asr/sync`）回應裡新增的 `segments` 讀分數的；既有欄位與行為不變，自己直接呼叫辨識服務、不讀這個欄位的程式也不受影響：

```json
{
  "object": "transcription",
  "text": "…",
  "model_id": "whisper-large-v2-taiwanese-hakka-v1",
  "segments": [
    {"start_s": 0.0, "end_s": 1.8, "text": "…",
     "no_speech_prob": 0.02, "avg_logprob": -0.21, "compression_ratio": 0.9}
  ]
}
```

- `segments` 只列有文字的段，`text` 是該段去掉頭尾空白的文字；整段音檔沒有文字時是 `[]`。
- `no_speech_prob`：沒人講話的機率，0～1，越高越可能是靜音或雜音。華語、英語用的 `whisper-large-v3-turbo` 這個值實測永遠是 0，所以華語、英語改看下一項。
- `avg_logprob`：平均對數機率，≤ 0，越接近 0 模型越有把握。
- `compression_ratio`：文字壓縮比，異常偏高通常是一直重複的幻覺字幕（目前沒有用它丟句子）。
- 模型沒給的那一項是 `null`；不提供分數的模型（`voxmosa-hakka-zipformer-r3`）回應裡**沒有** `segments` 這個鍵。

**為什麼噪音門檻預設關。** 實測（voice-agent-kit 的 [raw-level 說明](https://github.com/AIHakkaLab/agent-kits/blob/main/packages/voice-agent-kit/docs/raw-level.md)「Noise threshold」）它擋得住穩定背景噪音，但說完話半秒內緊接著大聲的聲音（關門、音樂響起）時，那句話可能被當成太小聲丟掉，沒達到「不誤丟說話」的預設開啟條件。要開它，先開 `HAKKAGPT_VOICE_RAW_LEVEL`，且用戶端要回報原始音量（`agent-client` 0.2.0 以上）；其他麥克風不受影響。

**hakkaGPT 自己的實測**（2026-12-13，測試前端在 Chromium 用假麥克風播音檔，經過 hakkaGPT 語音助理，辨識服務是有可信度欄位的 gohakka 辨識服務，在它前面計算請求次數；每個情境各開一個房間；原始音量開著、`agent-client` 0.2.0）：

| 情境 | 三項都關（等於改版前） | 三項都開 |
| --- | --- | --- |
| 安靜 2 秒 → 穩定背景噪音 12 秒（MUSAN 噪音，−40 與 −30 dBFS 各一）→ 安靜 5 秒 → 華語 −45 dBFS | 噪音送了 1 次與 3 次辨識，出現「Heeeee」與三句英文的幻覺字幕；最後的華語辨識正確 | 噪音 0 次（3 段被當太小聲丟掉，門檻升到 −31.3 與 −28.8 dBFS）；最後的華語辨識正確 |
| 自動語言：客語一句後，下一句客語判斷逾時（測試替身讓判斷超過 3 秒，辨識是真的） | 第二句送華語模型，字幕是「長門天宮一早晨,臺北為六歲馬。」 | 第二句沿用客語模型，字幕正確 |
| 華語一句，辨識回應的分數改成「很可能不是說話」（真的辨識，分數由測試換掉） | 照常出字幕、助理回答 | 不出字幕、助理沒有回答；紀錄 `low_confidence`、分數 −3.0 |
| 一進房就小聲說話（華語 −45 dBFS）、回覆播放中說「停」、華語英語客語手動與自動 | — | 全部辨識正確、「停」照常打斷 |

真實模型在這些說話上給的分數都遠離門檻（客語 `no_speech_prob` 約 0，華語英語 `avg_logprob` −0.04～−0.66）；上面關閉時噪音產生的幻覺字幕，`avg_logprob` 是 −0.97～−1.37，沒有低於華語的 −1.5，所以這類幻覺要靠噪音門檻或原始音量擋，可信度規則擋不到。

**限制。**
- 通話第一句就遇到語言判斷逾時，仍當華語；剛換語言的那句若逾時，會沿用上一句的語言而判錯。
- 電視或旁人清楚講話的聲音，分數像真的在說話，仍可能被辨識成字幕。

**除錯紀錄**（語音助理的日誌，都不含說話內容）：
- 因可信度被丟的句子：`voice_utterance_dropped`，`reason: "low_confidence"`，並有 `confidence_score`（用了哪項分數）、`confidence_threshold`、`confidence_scores`（每段的值）；同一句的 `voice_utterance_trace` 為 `outcome: "dropped"`、`reason: "low_confidence"`。
- 語言判斷：每句自動判斷的 `voice_language_identified` 有 `identify_error`（`timeout` 或錯誤種類）與 `reused_language`（`true` 表示沿用了上一句的語言），`language` 是實際送辨識的語言。
- 噪音門檻開著時，原始音量麥克風被當太小聲丟掉的一句話，`voice_utterance_dropped` 另帶 `noise_dbfs`（環境噪音估計），`min_loudest_dbfs` 是實際用的門檻。

## 10. 在 Next.js 安裝用戶端套件

用戶端套件：[`@aihakkalab/agent-client`](https://github.com/AIHakkaLab/agent-kits/tree/main/packages/agent-client)，原始碼在 AIHakkaLab/agent-kits 的 `packages/agent-client/`，版本與更新說明見 [CHANGELOG](https://github.com/AIHakkaLab/agent-kits/blob/main/packages/agent-client/CHANGELOG.md)。它只用標準 Web API 與 `livekit-client`（安裝套件時會一起裝），沒有任何框架相依（`src/imports.test.ts` 會檢查這點）。所有功能都從套件根目錄匯入：

| 匯入 | 內容 |
| --- | --- |
| 型別（`StoredMessage`、`NativeEvent`…） | 所有傳輸格式（對應 OpenAPI）。 |
| `createApi`、`tokenCache` | 所有 `/api/v2/assistant/*` 呼叫；`tokenCache` 自動換權杖。 |
| `HAKKAGPT_PROTOCOL` | 套件預設用的 hakkaGPT 協定名字（API 開頭、語音通行證路徑、語音事件頻道、切換語言 RPC）。接 hakkaGPT 不用設定。 |
| `readFrames` | 讀 SSE 事件。 |
| `startTurn` | 一則訊息從送出到確定結果，含斷線恢復。 |
| `applyEvent` 等 | 從原生事件組出現場回覆（文字與工具的參數、結果）。 |
| `formatToolData` | 把工具的參數與結果轉成好讀的 YAML。 |
| `createChat` | 聊天畫面用的狀態控制器（對話、歷史、佇列、插隊、停止）。 |
| `createVoice` | 語音房間控制器（麥克風、字幕、播放、打斷、語言）。 |

步驟：

1. **安裝套件**（只要做一次）：
   1. 到 GitHub → Settings → Developer settings → Personal access tokens → **Tokens (classic)** 建一個權杖，只勾 `read:packages`。你的帳號要在 AIHakkaLab 組織裡。
   2. 把權杖放在環境變數，例如 shell 設定檔裡 `export GITHUB_PACKAGES_TOKEN=<權杖>`；CI 或部署平台則設成機密變數。**權杖不要寫進任何檔案或版控。**
   3. 在專案根目錄（`package.json` 旁）建 `.npmrc`。檔案裡只寫變數名稱，所以這個檔案可以進版控：

      ```ini
      @aihakkalab:registry=https://npm.pkg.github.com
      //npm.pkg.github.com/:_authToken=${GITHUB_PACKAGES_TOKEN}
      ```

   4. 安裝：`npm install @aihakkalab/agent-client`（`livekit-client` 會一起裝，版本範圍 `^2.23.0`；測試站用的是 2.23.0）。之後 `npm ci` 也能裝，只要環境變數在。
   5. 有了這個 `.npmrc`，這個專案的**每一次** `npm install`／`npm ci`（含 CI、其他同事）都需要 `GITHUB_PACKAGES_TOKEN`；沒設時 npm 會直接報驗證錯誤。看到 `401`、`403` 或 `404`：檢查權杖有沒有設、過期沒、有沒有勾 `read:packages`、帳號是否在 AIHakkaLab 組織；組織若啟用 SSO，要在權杖頁面替 AIHakkaLab 按「Configure SSO」授權。
   6. 套件只提供 ES 模組（沒有 CommonJS）；Next.js 直接可用，若用 Jest 測試需開啟 ESM 支援或改用 Vitest。
2. **權杖路由**：照 [2.2 節](#22-在你的伺服器換權杖)寫 `app/api/hakka-token/route.ts`。API 金鑰放在伺服器環境變數（例如 `HAKKA_API_KEY`，**不要**加 `NEXT_PUBLIC_` 前綴）。
3. **同網域轉送**：瀏覽器打你網域的 `/api/v2/assistant/*`，轉給閘道器。可以用反向代理（nginx：`proxy_buffering off;` 讓 SSE 不被緩衝），或寫一個接住所有子路徑的 Route Handler（`[...path]`），照搬參考實作 [`testui/src/lib/server/proxy.ts`](../testui/src/lib/server/proxy.ts) 的規則：只轉 `authorization`、`content-type`、`accept` 三個請求標頭，原樣回傳 body 串流。

   ```ts
   // app/api/v2/assistant/[...path]/route.ts
   export const dynamic = 'force-dynamic';
   export const runtime = 'nodejs';

   async function pass(request: Request) {
   	const url = new URL(request.url);
   	const headers = new Headers();
   	for (const name of ['authorization', 'content-type', 'accept']) {
   		const value = request.headers.get(name);
   		if (value) headers.set(name, value);
   	}
   	const hasBody = !['GET', 'HEAD'].includes(request.method);
   	const upstream = await fetch(process.env.HAKKA_GATEWAY_URL + url.pathname + url.search, {
   		method: request.method, headers, signal: request.signal, cache: 'no-store',
   		body: hasBody ? await request.arrayBuffer() : undefined
   	});
   	const out = new Headers();
   	for (const name of ['content-type', 'cache-control', 'x-request-id']) {
   		const value = upstream.headers.get(name);
   		if (value) out.set(name, value);
   	}
   	out.set('X-Accel-Buffering', 'no');
   	return new Response(upstream.body, { status: upstream.status, headers: out });
   }
   export { pass as GET, pass as POST, pass as PATCH, pass as DELETE };
   ```

   不要轉 `/api/v2/auth/*`：那是你的伺服器用 API 金鑰呼叫的，不該讓瀏覽器碰到。
4. **在 Client Component 裡使用**（檔案開頭 `'use client'`）。控制器是一般物件，用 `useSyncExternalStore` 接到 React：

   ```tsx
   'use client';
   import { useEffect, useState, useSyncExternalStore } from 'react';
   import {
   	createApi, createChat, createVoice, tokenCache, type ChatController, type VoiceController
   } from '@aihakkalab/agent-client';

   type Hakka = { chat: ChatController; voice: VoiceController };

   // 控制器在 effect 裡建立、在同一個 effect 的清除函式裡 dispose。
   // React 開發模式會掛載兩次；這樣寫，第二次掛載會拿到全新的控制器，不會用到已 dispose 的。
   export function Assistant({ userId, sessionId }: { userId: string; sessionId: string }) {
   	const [hakka, setHakka] = useState<Hakka | null>(null);
   	useEffect(() => {
   		const getToken = tokenCache(async () => (await fetch('/api/hakka-token', { method: 'POST' })).json());
   		const api = createApi({ baseUrl: '', getToken }); // '' = 同網域，經第 3 步轉送
   		const chat = createChat({ api, userId });
   		const voice = createVoice({ api, chat });
   		setHakka({ chat, voice });
   		return () => {
   			voice.dispose();
   			chat.dispose();
   			setHakka(null);
   		};
   	}, [userId]);
   	return hakka ? <AssistantView {...hakka} sessionId={sessionId} /> : null;
   }

   function AssistantView({ chat, voice, sessionId }: Hakka & { sessionId: string }) {
   	const state = useSyncExternalStore(chat.subscribe, chat.getState, chat.getState);
   	const voiceState = useSyncExternalStore(voice.subscribe, voice.getState, voice.getState);

   	useEffect(() => {
   		void chat.openSession(sessionId); // 換對話時，語音控制器會自己離開舊房間
   		const offline = () => chat.dropConnections();
   		window.addEventListener('offline', offline);
   		return () => window.removeEventListener('offline', offline);
   	}, [chat, sessionId]);

   	// 依 state.history、state.turns、state.queue、voiceState.phase … 畫畫面；
   	// 送出：chat.send(text)；停止：chat.stop()；開始通話（要在點擊事件裡）：voice.start()
   	return null;
   }
   ```

   `createApi({ baseUrl, getToken })` 不帶 `protocol` 就是 hakkaGPT 的名字，接 hakkaGPT 時不用設定。`createChat` 與 `createVoice` 的實際參數和可用欄位，以套件的 [README](https://github.com/AIHakkaLab/agent-kits/tree/main/packages/agent-client#readme) 與型別為準（`ChatState`、`VoiceState`）。這些控制器用到 `window`、`fetch` 串流與 LiveKit，只能在瀏覽器執行，不要在 Server Component 或伺服器端算繪時建立。
5. **錯誤文案**：模組回報的是錯誤碼（`state.error`、`voiceState.error.kind`），請依[第 8 節](#8-錯誤格式與錯誤碼)、[9.7 節](#97-語音錯誤)寫自己的中文文案。
6. **時間**：照[第 7 節](#7-歷史訊息與時間一律-utc)轉成台灣時間顯示。

**升級**：V2 協定有變動或我們修了錯時，會發布新版本並在 [CHANGELOG](https://github.com/AIHakkaLab/agent-kits/blob/main/packages/agent-client/CHANGELOG.md) 寫明改了什麼、你要不要改程式。升級步驟：

1. 讀 CHANGELOG 裡比你目前版本新的段落（目前版本：`npm ls @aihakkalab/agent-client`）。
2. 修正版（例如 0.1.0 → 0.1.1）只修錯、介面不變：`npm update @aihakkalab/agent-client`。
3. 次版本（例如 0.1.x → 0.2.0）可能改介面：`npm install @aihakkalab/agent-client@0.2.0`，照 CHANGELOG 改程式，再跑你的編譯與測試。
4. 提交更新後的 `package.json` 與 lock 檔。

## 11. 上線前檢查清單

- [ ] API 金鑰只在伺服器；瀏覽器的任何請求與回應都看不到 `hkg_`。
- [ ] 登出時呼叫 `POST /api/v2/auth/users/revoke`。
- [ ] 收到 401 時換一次權杖重試，再 401 導回登入。
- [ ] 每則訊息自己產生 `request_id`，斷線後用同一個 ID 恢復，絕不換新 ID 重送。
- [ ] 只有 `final`／最終狀態才結束一輪；`final` 後以歷史取代現場文字。
- [ ] 只有 `cancelled` 才顯示「已停止」。
- [ ] 歷史的 `created_at` 補 `Z` 當 UTC，再轉 Asia/Taipei 顯示。
- [ ] `hint` 區塊不顯示；有 `label` 的客語分段顯示「此段為華語」。
- [ ] 語音：等助理 `listening` 再開麥克風；只接受 `isAgent` 參與者的事件；每次通話拿新通行證。
- [ ] 語音：助理有 `agent_kits.audio_input` 公告時，關掉麥克風自動增益並回報（`agent-client` 0.2.0 以上自動做，見 9.10）。
- [ ] SSE 經過的每一層代理都關掉緩衝與壓縮。
