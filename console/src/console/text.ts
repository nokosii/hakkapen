import type { ConsoleErrorCode } from './api';

/** hakkaGPT console wording (Traditional Chinese); official UI keeps its own en/zh resources. */
export const text = {
	title: 'hakkaGPT 監控後台',
	readOnly: '唯讀：無法傳送、修改或刪除',
	refresh: '重新整理',
	activityNote: '依最近活動排序，時間為台灣時間',
	loadOlder: '載入較早訊息',
	loadingOlder: '正在載入較早訊息…',
	loading: '載入中…',
	checking: '正在讀取對話清單…',
	emptyList: '目前沒有任何對話。',
	emptyConversation: '這個對話沒有已儲存的訊息。',
	pickConversation: '從清單選擇一個對話以檢視內容。',
	forbidden: '後台伺服器的管理者金鑰無效或不是管理者金鑰，無法讀取資料。',
	notFound: '找不到這個對話的紀錄。',
	unavailable: '服務暫時無法使用，資料未載入（不代表沒有紀錄）。',
	invalid: '請求無效，請重新整理後再試。',
	retry: '重試',
	renderFailed: '這則紀錄無法以標準格式顯示，以下為原始儲存內容。',
	appFailed: '後台發生錯誤，請重新整理頁面。',
	openList: '開啟對話清單',
	collapseList: '收合對話清單',
	expandList: '展開對話清單',
	ownerSelect: '選擇使用者',
	ownerGroup: '使用者',
	allOwners: '所有使用者',
	owner: (id: string) => `使用者 ${id}`,
	messages: (count: number) => `${count} 則訊息`,
	moreSessions: '只列出最近 500 個對話。',
	deleted: '已刪除',
	deletedAt: (time: string) => `已刪除 · ${time}`,
	untitled: '（尚無標題）',
	noRecord: '無紀錄',
	none: '無',
	yes: '是',
	no: '否',
	seconds: (value: string) => `${value} 秒`,
	zoneless: (value: string) => `${value}（儲存值未含時區）`,
	rawData: '原始資料',
	details: { label: '訊息詳情', showAll: '顯示所有詳情', usage: '用量', status: '狀態與時間' },
	usage: { input: '輸入', output: '輸出', cacheWrite: '快取寫入', cacheHit: '快取命中', cacheRatio: '快取命中比率（命中 ÷ 輸入）' },
	status: { finishReason: '結束原因', errorType: '錯誤類型', startedAt: '開始時間', finishedAt: '結束時間' },
	failure: {
		error: (type: string) => `錯誤訊息（${type}）`,
		interrupted: (name: string, id: string) => `工具中斷：${name}（${id}）`,
		original: '資料庫原文',
		display: (value: string) => `使用者端顯示為：${value}`,
	},
	presentationError: (value: string) => `呈現失敗：${value}`,
	raw: {
		freeText: '這筆資料是文字原文，未轉成 YAML。',
		malformed: '這筆資料無法轉成 YAML，以下為 JSON 原文。',
		unreadable: '這筆資料無法轉成 YAML，也無法轉成 JSON。',
		copy: '複製 JSON',
		copied: '已複製 JSON。',
		copyFailed: '複製失敗：瀏覽器未允許寫入剪貼簿。',
	},
} as const;

export function errorText(code: ConsoleErrorCode): string {
	return { forbidden: text.forbidden, not_found: text.notFound,
		invalid: text.invalid, unavailable: text.unavailable }[code];
}

const toolStates: Record<string, string> = {
	success: '成功',
	error: '失敗',
	interrupted: '已中斷',
	denied: '已拒絕',
	running: '儲存時尚未完成',
};

/** Static label for a stored tool result state; no stored result (or an unknown state) is 結果未知. */
export function toolStateText(state: string | undefined): string {
	return (state && Object.hasOwn(toolStates, state) ? toolStates[state] : undefined) ?? '結果未知';
}

/** Every time is shown in Taiwan time, whatever the viewer's own zone; the server stores UTC. */
export const DISPLAY_ZONE = 'Asia/Taipei';

const displayTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: DISPLAY_ZONE });
const displayDay = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: DISPLAY_ZONE });

/** A stored UTC time as Taiwan time. */
export function formatActivity(iso: string): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime()) ? iso : displayTime.format(date);
}

/** Whether a stored UTC time falls on today's date in Taiwan. */
export function isTodayInTaiwan(iso: string, now: Date = new Date()): boolean {
	const date = new Date(iso);
	return !Number.isNaN(date.getTime()) && displayDay.format(date) === displayDay.format(now);
}
