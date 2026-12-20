<script lang="ts">
	import { onDestroy, onMount, setContext, tick, untrack } from 'svelte';
	import {
		createApi,
		createChat,
		AgentApiError,
		tokenCache,
		USER_ID_PATTERN,
		type ChatController,
		type ChatState,
		type UserToken
	} from '@aihakkalab/agent-client';
	import Badge from '$lib/ui/Badge.svelte';
	import Composer from '$lib/ui/Composer.svelte';
	import { errorText, RECOVERING, stopResult as stopLabel } from '$lib/ui/copy';
	import Icon from '$lib/ui/Icon.svelte';
	import QueuePanel from '$lib/ui/QueuePanel.svelte';
	import Sidebar from '$lib/ui/Sidebar.svelte';
	import Transcript from '$lib/ui/Transcript.svelte';
	import Welcome from '$lib/ui/Welcome.svelte';
	import ConversationWelcome from '$lib/ui/ConversationWelcome.svelte';
	import ScenarioDesk from '$lib/ui/ScenarioDesk.svelte';

 let { data }: { data: { guarded: boolean; localChat?: boolean; visitorId?: string | null; researchMode?: boolean } } = $props();

	const DEFAULT_USER = 'tester-a';
	async function suggest(text: string) {
		workspace = 'conversation';
		draft = text;
		await tick();
		document.getElementById('message')?.focus();
	}

	let chat: ChatController | null = null;
	let view = $state<ChatState | null>(null);
 let researchConsent = $state(false);
 setContext('remember-vocabulary',(word:string,meaning:string)=>untrack(()=>{
  if(!view)return;
  try {const key=`hakkagpt-vocabulary-v1:${view.userId}`;const rows=JSON.parse(localStorage.getItem(key)||'[]');
   localStorage.setItem(key,JSON.stringify([{word,meaning},...rows.filter((row:{word:string})=>row.word!==word)].slice(0,100)));}catch{}
 }));
 setContext('hakka-interactions', {
  meta: () => untrack(() => ({session_id:view?.sessionId ?? '',research_consent:researchConsent})),
  event: (event_type:string,payload:Record<string,unknown> = {}) => untrack(() => {
   void fetch('/testui/sovereignty/event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({event_type,session_id:view?.sessionId ?? '',payload:{...payload,consent:researchConsent}})}).catch(() => {});
  })
 });
	let drawerOpen = $state(false);
	let workspace = $state<'conversation' | 'free' | 'scenario'>('conversation');
	let deskNotice = $state('');
	setContext('add-to-writing-draft', (word: string) => {
		if (!view) return;
		try {
			const key = `hakkagpt-writing-v1:${view.userId}`;
			const saved = JSON.parse(localStorage.getItem(key) ?? '{}');
			const previous = typeof saved.manuscript === 'string' ? saved.manuscript : '';
			localStorage.setItem(key, JSON.stringify({ ...saved, manuscript: previous + (previous ? '\n' : '') + word }));
			deskNotice = `「${word}」已加入草稿末尾，可以繼續編寫。`;
			workspace = 'free';
		} catch { deskNotice = '無法儲存草稿，請先複製詞彙並下載你的草稿。'; }
	});
	let promoting = $state<string | null>(null);
	let draft = $state('');
	let restored: object | null = null;
	let recoveringSession = $state(false);
	let sessionNotice = $state('');
	const retriedSessions = new Set<string>();
	let recoveryAttempted = false;
	// A refused message (e.g. queue full) goes back into the input box, unless the user already typed anew.
	$effect(() => {
		const error = view?.error;
		if (error?.code === 'session_not_found' && error.status === 404 && !recoveringSession && !recoveryAttempted) {
			const current = chat;
			const sessionId = view?.sessionId;
			if (current && sessionId && !retriedSessions.has(sessionId)) {
				retriedSessions.add(sessionId);
				recoveryAttempted = true;
				restored = error;
				void recoverSession(current, error.action === 'send' ? error.text : undefined);
				return;
			}
		}
		if (!error || error === restored || error.action !== 'send' || !error.text) return;
		restored = error;
		if (!draft.trim()) draft = error.text;
	});

	async function recoverSession(current: ChatController, text: string | undefined) {
		recoveringSession = true;
		sessionNotice = '';
		try {
			await current.openSession(null);
			if (chat !== current) return;
			remember(current.getState().userId, null);
			await current.refreshSessions();
			if (chat !== current) return;
			const id = await current.createSession();
			if (chat !== current) return;
			if (!id) {
				if (text && !draft.trim()) draft = text;
				sessionNotice = '無法建立新對話，請稍後再試。原問題已保留。';
				return;
			}
			remember(current.getState().userId, id);
			// A definite send 404 is rejected before any message is stored. Never retry network failures.
			if (text) current.send(text);
		} finally { recoveringSession = false; }
	}

	/** Asks this app's server for a token; the API key never leaves the server. */
	function mint(userId: string) {
		return async (): Promise<UserToken> => {
			const response = await fetch('/testui/token', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ user_id: userId })
			});
			if (response.status === 401) {
				// The test site's login ended (logged out, revoked or expired): log in again.
				location.replace(`/guard/login?next=${encodeURIComponent(location.pathname + location.search)}`);
			}
			const body = await response.json();
			if (!response.ok) throw new AgentApiError(response.status, body.error ?? 'token_exchange_failed', body.message ?? '');
			return body;
		};
	}

	function remember(userId: string, sessionId: string | null) {
		const url = new URL(location.href);
		url.searchParams.set('user', userId);
		if (sessionId) url.searchParams.set('session', sessionId);
		else url.searchParams.delete('session');
		history.replaceState(history.state, '', url);
	}

	async function connect(userId: string, sessionId: string | null = null) {
		chat?.dispose();
		function consentRequest(input: RequestInfo | URL, init: RequestInit = {}) {
   if (String(input).endsWith('/assistant/text/stream') && typeof init?.body === 'string') {
    return fetch(input,{...init,body:JSON.stringify({...JSON.parse(init.body),research_consent:researchConsent})});
   }
   return fetch(input,init);
  }
  const consentFetch = Object.assign(consentRequest, fetch);
  const api = createApi({ baseUrl: '', getToken: tokenCache(mint(userId)), fetch: consentFetch });
		const next = createChat({ api, userId });
		chat = next;
		next.subscribe((state) => {
			view = state;
		});
		view = next.getState();
		remember(userId, sessionId);
		await next.refreshSessions();
		if (chat !== next) return;
		const known = next.getState().sessions.some((s) => s.session_id === sessionId);
		await next.openSession(known ? sessionId : null);
		if (chat === next && next.getState().sessionsLoaded && !known) {
			remember(userId, null);
		}
	}

	async function open(sessionId: string | null) {
		workspace = 'conversation';
		drawerOpen = false;
		if (!chat || !view) return;
		remember(view.userId, sessionId);
		await chat.openSession(sessionId);
	}

	async function create() {
		workspace = 'conversation';
		drawerOpen = false;
		const id = await chat?.createSession();
		if (id && view) remember(view.userId, id);
	}

	async function send(text: string) {
		if (recoveringSession) { if (!draft.trim()) draft = text; return; }
		recoveryAttempted = false;
		if (!view?.sessionId) await create();
		if (view?.sessionId) await chat?.send(text);
		else if (!draft.trim()) draft = text;
	}

	async function remove(sessionId: string) {
		if (!confirm('刪除這個對話？刪除後無法再開啟。')) return;
		await chat?.deleteSession(sessionId);
		if (view && !view.sessionId) remember(view.userId, null);
	}

	async function promote(requestId: string) {
		promoting = requestId;
		try {
			await chat?.promote(requestId);
		} finally {
			promoting = null;
		}
	}

	onMount(() => {
		// A dead network often leaves streams silent rather than broken: cut them and recover at once.
		const offline = () => chat?.dropConnections();
		addEventListener('offline', offline);
		const params = new URLSearchParams(location.search);
		const user = params.get('user');
		void connect(data.visitorId || (user && USER_ID_PATTERN.test(user) ? user : DEFAULT_USER), params.get('session'));
		return () => removeEventListener('offline', offline);
	});
	onDestroy(() => {
		chat?.dispose();
	});

	const title = $derived(view?.sessions.find((s) => s.session_id === view?.sessionId)?.title ?? (view?.sessionId ? '未命名對話' : '客語寫作好夥伴'));
	const running = $derived(
		!!view && (view.queue.some((r) => r.status === 'running') || view.turns.some((t) => t.status === 'running'))
	);
	const recovering = $derived(!!view && view.turns.some((t) => t.phase === 'recovering' || t.phase === 'polling'));
	const stopResult = $derived(view?.lastStop ? stopLabel(view.lastStop.outcome) : null);
</script>

<div class="app" class:drawer-open={drawerOpen}>
	<aside class="side" aria-label="側欄" data-testid="sidebar">
		{#if view}
			<Sidebar
				sessions={view.sessions}
				loaded={view.sessionsLoaded}
				activeId={view.sessionId}
				onCreate={create}
				onOpen={open}
				onDelete={remove}
				guarded={data.guarded}
			/>
		{/if}
	</aside>
	{#if drawerOpen}
		<button class="scrim" aria-label="關閉側欄" onclick={() => (drawerOpen = false)}></button>
	{/if}

	<main class="main">
		<header class="bar">
			<button class="ghost menu" aria-label="開啟側欄" aria-expanded={drawerOpen} onclick={() => (drawerOpen = true)} data-testid="open-drawer"><Icon name="menu" /></button>
			<nav class="workspace-tabs" aria-label="工作區"><button class="desk-toggle" class:chosen={workspace === 'conversation'} aria-pressed={workspace === 'conversation'} onclick={() => (workspace = 'conversation')} data-testid="conversation-toggle">查詢對話</button><button class="desk-toggle" class:chosen={workspace === 'free'} aria-pressed={workspace === 'free'} onclick={() => (workspace = 'free')} data-testid="writing-desk-toggle">自由寫字桌</button><button class="desk-toggle" class:chosen={workspace === 'scenario'} aria-pressed={workspace === 'scenario'} onclick={() => (workspace = 'scenario')} data-testid="scenario-desk-toggle">情境寫字桌</button></nav>
			<div class="heading">
				<h1 data-testid="session-title">{workspace === 'scenario' ? '情境寫字桌' : workspace === 'free' ? '自由寫字桌' : title}</h1>
			</div>
			<div class="status">
				{#if recovering}
					<Badge of={RECOVERING} testid="connection" />
				{/if}
			</div>
		</header>

		{#if sessionNotice}<div class="banner draft-notice" role="status"><span>{sessionNotice}</span><button class="ghost" aria-label="關閉對話訊息" onclick={() => sessionNotice = ''}><Icon name="close" /></button></div>{/if}
		{#if deskNotice}<div class="banner draft-notice" role="status"><span>{deskNotice}</span><button class="ghost" aria-label="關閉草稿訊息" onclick={() => deskNotice = ''}><Icon name="close" /></button></div>{/if}
		{#if view?.error}
			<div class="banner danger" role="alert" data-testid="error">
				<Icon name="alert" /><span>{errorText(view.error)}</span>
				<button class="ghost" aria-label="關閉訊息" onclick={() => chat?.clearError()}><Icon name="close" /></button>
			</div>
		{/if}

		{#if view && workspace === 'scenario'}
			<ScenarioDesk onSuggest={suggest} userId={view.userId} />
		{:else if view && workspace === 'free'}
			<Welcome onSuggest={suggest} userId={view.userId} />
		{:else if view}
			{#if !view.sessionId || (view.historyLoaded && view.history.length === 0 && view.turns.length === 0)}
				<ConversationWelcome onSuggest={suggest} />
			{:else}
			<Transcript
				history={view.history}
				loaded={view.historyLoaded}
				hasOlder={!!view.olderCursor}
				turns={view.turns}
				notices={view.notices}
				stoppingId={view.stopping?.requestId ?? null}
				onLoadOlder={() => chat?.loadOlder()}
			/>
			{/if}
			<QueuePanel queue={view.queue} busy={promoting} onPromote={promote} />
			{#if stopResult}
				<div class="stop-result" role="status" data-testid="stop-result" data-outcome={view.lastStop?.outcome}>
					<Badge of={stopResult} />
				</div>
			{/if}
			<Composer bind:text={draft} disabled={recoveringSession} canStop={running} stopping={!!view.stopping} onSend={send} onStop={() => chat?.stop()} />
		{/if}
		<footer class="footnote">
   {#if data.researchMode}<label class="research-consent"><input type="checkbox" bind:checked={researchConsent} />我同意本次互動供研究分析；草稿全文僅在研究設定允許時記錄，可隨時取消。</label>{/if}
			<p class="credits"><strong class="credit-unit"><span>執行單位：</span><span>國立聯合大學客家研究學院、</span><span>智慧客家實驗室</span></strong><span class="credit-divider" aria-hidden="true">|</span><strong class="credit-unit"><span>補助單位：</span><span>客家委員會</span></strong></p>
		</footer>
	</main>
</div>

<style>
 .workspace-tabs {display:flex;gap:4px;flex-shrink:0;} .desk-toggle {flex-shrink:0;font-size:14px;} .desk-toggle.chosen {background:var(--accent-soft);border-color:var(--accent);color:var(--accent);} .draft-notice {background:var(--accent-soft);color:var(--accent);font-size:14px;}

	.footnote {flex-shrink:0;text-align:center;color:var(--muted);margin:0;padding:0 16px 12px;font-size:13px;font-weight:700;line-height:1.7;}
	.footnote p {margin:0;}
	.credits {display:flex;flex-wrap:wrap;justify-content:center;align-items:baseline;gap:4px 8px;}
	.credit-unit {display:flex;flex-wrap:wrap;justify-content:center;max-width:100%;font-weight:700;row-gap:2px;}
	.credit-unit span {display:inline-block;}
	@media(max-width:650px) {
		.credits {flex-direction:column;align-items:center;gap:4px;}
		.credit-divider {display:none;}
	}
	.app {
		display: grid;
		grid-template-columns: var(--sidebar) minmax(0, 1fr);
		height: 100dvh;
		overflow: hidden;
	}
	.side {
		background: var(--surface);
		border-right: 1px solid var(--border);
		min-height: 0;
		overflow: hidden;
	}
	.main {
		display: flex;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
	}
	.bar {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 8px 16px;
		border-bottom: 1px solid var(--border);
		background: var(--surface);
		min-height: 61px;
	}
	.menu {
		display: none;
	}
	.heading {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: baseline;
		gap: 12px;
		flex-wrap: wrap;
	}
	h1 {
		font-size: 18px;
		font-weight: 700;
		margin: 0;
		line-height: 1.5;
		overflow-wrap: anywhere;
	}
	.status {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.banner {
		display: flex;
		align-items: center;
		gap: 8px;
		width: calc(100% - 32px);
		max-width: 828px;
		margin: 8px auto 0;
		padding: 0 0 0 12px;
		border-radius: var(--radius-s);
	}
	.banner span {
		flex: 1;
	}
	.banner.danger {
		background: var(--danger-soft);
		color: var(--danger);
	}
	.stop-result {
		max-width: 860px;
		width: 100%;
		margin: 8px auto 0;
		padding: 0 16px;
	}
	.scrim {
		display: none;
	}

	@media (max-width: 899px) {
		.app {
			grid-template-columns: minmax(0, 1fr);
		}
		.side {
			position: fixed;
			inset: 0 auto 0 0;
			width: min(320px, 86vw);
			z-index: 20;
			transform: translateX(-100%);
			transition: transform 0.2s ease;
			visibility: hidden;
		}
		.drawer-open .side {
			transform: none;
			visibility: visible;
		}
		.scrim {
			display: block;
			position: fixed;
			inset: 0;
			z-index: 10;
			background: rgb(0 0 0 / 0.4);
			border: 0;
			border-radius: 0;
		}
		.menu {
			display: inline-flex;
		}
		.bar {
			padding: 8px;
			flex-wrap: wrap;
		}
		/* The user is shown in the drawer; the header keeps one line for the title. */
		.status:has(:global([data-testid='connection'])) {
			order: 3;
			width: 100%;
			justify-content: space-between;
		}
	}
	@media (max-width: 580px) {
		.heading { display: none; }
		.menu { order: -1; }
		.workspace-tabs { gap: 3px; }
		.desk-toggle { padding: 0 7px; font-size: 13px; }
	}
</style>
