/** Traditional Chinese wording of the test front end, in one place. */
import type { CancelStatus, ChatError, LiveTurn, Notice, RequestStatus, ToolState, VoiceLanguage, VoicePhase } from '@aihakkalab/agent-client';

/** By the gateway's error codes (an open set; unknown codes get a generic line). */
const ERRORS: Record<string, string> = {
	pending_input_limit: '排隊已滿，請等目前的回覆結束再送。',
	invalid_token: '權杖失效，請重新整理頁面。',
	invalid_user_id: '使用者編號只能用英數字與 . _ : @ -，最多 128 字。',
	session_not_found: '找不到這個對話，可能已刪除，請從左側另選一個。',
	request_not_found: '找不到這則訊息，請重新整理頁面。',
	request_not_promotable: '這則訊息已經不在排隊中。',
	agent_service_unavailable: '助理暫時無法使用，請稍後再試。',
	gateway_unavailable: '連不上 V2 服務，請確認後端已啟動。',
	token_exchange_failed: '拿不到權杖，請確認測試金鑰有效。',
	testui_not_configured: '測試前端沒有 API 金鑰，請設定 HAKKA_TESTUI_API_KEY 後重啟。',
	network_error: '連不上伺服器，請檢查網路後再試。'
};

export const errorText = (error: ChatError): string => ERRORS[error.code] ?? `發生錯誤（${error.code}），請再試一次。`;

export type Tone = 'ok' | 'warn' | 'danger' | 'info';
export interface Label {
	label: string;
	tone: Tone;
	/** Status is never colour alone: every label has an icon. */
	icon: string;
}

export const NOTICE: Record<Notice['outcome'], Label> = {
	cancelled: { label: '已停止', tone: 'ok', icon: 'stop' },
	failed: { label: '回覆失敗，請再送一次', tone: 'danger', icon: 'alert' },
	interrupted: { label: '已中斷，請重新整理確認', tone: 'warn', icon: 'alert' },
	unresolved: { label: '無法確認結果，請重新整理', tone: 'warn', icon: 'alert' }
};

export const STOP_RESULT: Record<Exclude<RequestStatus, 'queued' | 'running'> | 'unresolved' | 'already_ended' | 'stale', Label> = {
	cancelled: { label: '已停止（伺服器已確認）', tone: 'ok', icon: 'check' },
	completed: { label: '來不及停止，這輪已答完', tone: 'warn', icon: 'alert' },
	failed: { label: '這輪回覆失敗，請再送一次', tone: 'danger', icon: 'alert' },
	interrupted: { label: '已中斷，請重新整理確認', tone: 'warn', icon: 'alert' },
	unresolved: { label: '無法確認是否已停止，請重新整理', tone: 'warn', icon: 'alert' },
	already_ended: { label: '這輪已經結束', tone: 'warn', icon: 'alert' },
	stale: { label: '這輪已經結束', tone: 'warn', icon: 'alert' }
};

export const stopResult = (outcome: RequestStatus | 'unresolved' | CancelStatus): Label | null =>
	outcome in STOP_RESULT ? STOP_RESULT[outcome as keyof typeof STOP_RESULT] : null;

/** The badge under a live reply, by its phase. */
export const PHASE: Record<LiveTurn['phase'], Label> = {
	connecting: { label: '傳送中', tone: 'info', icon: 'clock' },
	live: { label: '回覆中', tone: 'info', icon: 'clock' },
	recovering: { label: '重新連線中', tone: 'warn', icon: 'wifi' },
	polling: { label: '確認結果中', tone: 'warn', icon: 'wifi' },
	waiting: { label: '排隊中', tone: 'info', icon: 'clock' },
	done: { label: '已結束', tone: 'info', icon: 'check' }
};

/** A live tool card's state. */
export const TOOL_STATE: Record<ToolState, Label> = {
	running: { label: '執行中', tone: 'info', icon: 'clock' },
	success: { label: '已完成', tone: 'ok', icon: 'check' },
	error: { label: '失敗', tone: 'danger', icon: 'alert' },
	interrupted: { label: '已中斷', tone: 'warn', icon: 'alert' },
	denied: { label: '已拒絕', tone: 'danger', icon: 'alert' },
	unknown: { label: '未確認', tone: 'warn', icon: 'info' }
};

/** Content the Service left out of an oversized live event. */
export const CONTENT_DEFERRED = '內容較大，答完後補上';

export const STOPPING: Label = { label: '停止中', tone: 'warn', icon: 'stop' };
export const UNFINISHED: Label = { label: '未答完', tone: 'warn', icon: 'alert' };
export const RECOVERING: Label = { label: '連線中斷，恢復中', tone: 'warn', icon: 'wifi' };

const TIME = new Intl.DateTimeFormat('zh-TW', {
	timeZone: 'Asia/Taipei',
	month: 'numeric',
	day: 'numeric',
	hour: '2-digit',
	minute: '2-digit',
	hour12: false
});

/** A UTC time from V2, shown in Taiwan time. Stored message times have no zone and are UTC. */
export function shortTime(value: string | undefined): string {
	if (!value) return '';
	const utc = /[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
	const date = new Date(utc);
	return Number.isNaN(date.getTime()) ? '' : TIME.format(date);
}

/** Voice mode. */
export const VOICE_LANGUAGE_LABEL: Record<VoiceLanguage, string> = { zh: '華語', hak: '客語', en: '英語', auto: '自動' };
/** A recognised utterance's language, as a tag on its caption (never `auto`). */
export const spokenLanguage = (language: string | undefined): string =>
	language && language !== 'auto' && language in VOICE_LANGUAGE_LABEL ? VOICE_LANGUAGE_LABEL[language as VoiceLanguage] : '語音';

/** Voice panel controls. */
export const VOICE_CONTROLS = {
	languages: '說話語言',
	switching: '切換中',
	start: '開始語音',
	restart: '重新開始語音',
	stop: '結束語音',
	micOff: '關閉麥克風',
	micOn: '開啟麥克風',
	playAudio: '播放回覆聲音',
	dismiss: '關閉訊息'
};

export const VOICE_PHASE: Record<VoicePhase, Label> = {
	off: { label: '語音未開啟', tone: 'info', icon: 'mic-off' },
	connecting: { label: '連線中', tone: 'info', icon: 'clock' },
	waiting: { label: '等待語音助理', tone: 'info', icon: 'clock' },
	listening: { label: '聆聽中', tone: 'ok', icon: 'mic' },
	muted: { label: '麥克風已關', tone: 'warn', icon: 'mic-off' },
	hearing: { label: '正在聽你說', tone: 'ok', icon: 'wave' },
	recognizing: { label: '辨識中', tone: 'info', icon: 'clock' },
	thinking: { label: '思考中', tone: 'info', icon: 'clock' },
	speaking: { label: '回覆播放中', tone: 'info', icon: 'volume' },
	reconnecting: { label: '語音重新連線中', tone: 'warn', icon: 'wifi' },
	ended: { label: '語音已中斷', tone: 'danger', icon: 'alert' }
};

/** How long the barge-in mark stays up after a reply was cut. */
export const BARGE_IN_SHOWN_MS = 6000;
export const BARGE_IN: Label = { label: '已插話，回覆停止播放', tone: 'warn', icon: 'hand' };
export const INTERRUPTED: Label = { label: '被插話打斷', tone: 'warn', icon: 'hand' };
export const MANDARIN_UNIT = (label: string): Label => ({ label, tone: 'warn', icon: 'info' });

/** Why a voice room ended; `user` and `session_changed` are not shown. */
export const VOICE_END: Record<string, string> = {
	idle: '太久沒有說話，語音已關閉，要再說請重新開始語音。',
	disconnected: '語音連線中斷，請重新開始語音。',
	closed: '語音已被伺服器結束，請重新開始語音。',
	failed: '語音沒有接通，請再按一次開始語音。'
};

/** By `voice_error` kind or the pass's error code (an open set; unknown codes get a generic line). */
const VOICE_ERRORS: Record<string, string> = {
	stt_unavailable: '這句沒有辨識成功，請再說一次。',
	stt_warming: '語音辨識正在啟動，請稍等幾秒再說。',
	agent_service_unavailable: '助理暫時無法回應，請重新開始語音。',
	tts_hakka_unavailable: '客語語音合成暫停，這段回覆只顯示文字。',
	voice_pending_limit: '說得太快，前面幾句還在排隊，請等回覆後再說。',
	voice_unavailable: '伺服器沒有開啟語音功能。',
	session_not_found: '找不到這個對話，請另選一個再開始語音。',
	connect_failed: '連不上語音伺服器，請檢查網路後再按一次。',
	microphone_unavailable: '拿不到麥克風，請允許瀏覽器使用麥克風後再開。',
	language_not_applied: '語言沒有切換成功，請再選一次。',
	network_error: '連不上伺服器，請檢查網路後再試。'
};

export const voiceErrorText = (kind: string): string => VOICE_ERRORS[kind] ?? `語音發生錯誤（${kind}），請再試一次。`;
