/**
 * Traditional Chinese for the official UI strings the console renders. The
 * official `zh` resource is Simplified; Taiwanese readers get this one. Keys
 * mirror `locales/zh.json`; a key missing here falls back to English.
 */
export const zhHantTranslations = {
	chat: {
		maxItersExceeded: { title: '已達到最大迭代次數', description: '輸入新訊息可繼續對話，或點擊繼續以完成目前任務。', continue: '繼續' },
		session: { label: '對話', today: '今天', earlier: '更早', emptyTitle: '沒有對話' },
	},
	common: { chat: '對話', message: '訊息', switchToEn: 'Switch to English', switchToZh: '切換為中文' },
	messageBubble: {
		thinking: '思考中',
		thinkingFor: '思考 {{duration}}',
		running: '執行中…',
		hintSource: {
			tool_output: '工具輸出', team: '團隊', team_message: '團隊訊息', schedule: '排程', system: '系統訊息',
			channel: '頻道', runtime_state: '執行狀態',
		},
		error: {
			title: '回覆失敗',
			authentication: '驗證失敗：請檢查模型的 API 金鑰或憑證。',
			permission: '請求被拒絕：目前憑證沒有存取這個模型或端點的權限。',
			rate_limit: '觸發限流或額度用盡：請稍後再試。',
			invalid_request: '送往模型的請求被判定為無效。',
			upstream: '上游模型服務回傳錯誤。',
			connection: '無法連線到模型服務：網路錯誤或逾時。',
			internal: '發生未預期的內部錯誤。',
			setup: '對話準備失敗：請檢查助理的模型、工具與知識庫設定。',
			unknown: '回覆因未知錯誤而失敗。',
		},
		copy: '複製',
	},
	tool: {
		callGeneric: '呼叫工具',
		summary: {
			separator: '，',
			bash_one: '執行 {{count}} 次指令', bash_other: '執行 {{count}} 次指令',
			read_one: '讀取 {{count}} 個檔案', read_other: '讀取 {{count}} 個檔案',
			edit_one: '編輯 {{count}} 個檔案', edit_other: '編輯 {{count}} 個檔案',
			search_one: '搜尋 {{count}} 個模式', search_other: '搜尋 {{count}} 個模式',
			todo_one: '更新 {{count}} 項待辦', todo_other: '更新 {{count}} 項待辦',
			mcp_one: '呼叫 {{count}} 次 MCP', mcp_other: '呼叫 {{count}} 次 MCP',
			fallback_one: '呼叫 {{count}} 次工具', fallback_other: '呼叫 {{count}} 次工具',
		},
	},
};
