<script lang="ts">
	import { type SessionSummary } from '@aihakkalab/agent-client';
	import { shortTime } from './copy';
	import Icon from './Icon.svelte';

	let {
		sessions,
		loaded,
		activeId,
		onCreate,
		onOpen,
		onDelete,
		guarded = false
	}: {
		sessions: SessionSummary[];
		loaded: boolean;
		activeId: string | null;
		onCreate: () => void;
		onOpen: (sessionId: string) => void;
		onDelete: (sessionId: string) => void;
		/** Behind the test site's login (#19): link to its devices and logout page. */
		guarded?: boolean;
	} = $props();

</script>

<div class="sidebar">
	<div class="brand"><span class="mark">客</span><div><strong>HakkaGPT</strong><span>客家主權AI：客天光</span></div></div>
	<button class="primary new" onclick={onCreate} data-testid="new-session"><Icon name="plus" />開啟查詢對話</button>

 <a class="account" href="/knowledge"><Icon name="info" />客語熟語典查詢</a>
 <a class="account" href="/research"><Icon name="shield" />資料與社群共治</a>
 <div class="section-label">最近的對話</div>
	<nav aria-label="對話列表" class="list" data-testid="session-list">
		{#if !loaded}
			<p class="muted">載入中……</p>
		{:else if sessions.length === 0}
			<p class="muted">還沒有對話</p>
		{/if}
		{#each sessions as session (session.session_id)}
			<div class="item" class:active={session.session_id === activeId}>
				<button class="ghost open" onclick={() => onOpen(session.session_id)} aria-current={session.session_id === activeId ? 'true' : undefined} data-testid="session-item">
					<span class="title">{session.title ?? '未命名對話'}</span>
					<span class="time">{shortTime(session.activity_at)}</span>
				</button>
				<button class="ghost delete" title="刪除對話" aria-label="刪除對話" onclick={() => onDelete(session.session_id)}><Icon name="trash" /></button>
			</div>
		{/each}
	</nav>

	{#if guarded}
		<a class="account" href="/guard/settings" data-sveltekit-reload data-testid="guard-settings"><Icon name="shield" />登入與裝置</a>
	{/if}
</div>

<style>
	.brand {display:flex;align-items:center;gap:12px;padding:12px 0 20px;}
	.mark {display:grid;place-items:center;width:46px;height:46px;background:var(--accent);color:var(--accent-text);border-radius:16px 16px 5px 16px;font-size:24px;}
	.brand strong {display:block;font-size:24px;letter-spacing:-1px;}
	.brand div span,.section-label {color:var(--muted);}
	.sidebar {
		display: flex;
		flex-direction: column;
		gap: 16px;
		padding: 16px;
		height: 100%;
		min-height: 0;
	}
	.new {
		width: 100%;
	}
	.account {
		display: flex;
		align-items: center;
		gap: 8px;
		min-height: 44px;
		padding: 0 12px;
		border-radius: var(--radius-s);
		color: var(--text);
		text-decoration: none;
		border-top: 1px solid var(--border);
	}
	.account:hover,
	.account:focus-visible {
		background: var(--surface-2);
	}
	.list {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.muted {
		color: var(--muted);
		margin: 0;
	}
	.item {
		display: flex;
		align-items: stretch;
		border-radius: var(--radius-s);
	}
	.item.active {
		background: var(--accent-soft);
	}
	.open {
		flex: 1;
		min-width: 0;
		flex-direction: column;
		align-items: flex-start;
		gap: 0;
		padding: 8px 12px;
		text-align: left;
	}
	.title {
		max-width: 100%;
		overflow: hidden;
		overflow-wrap: anywhere;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		white-space: normal;
	}
	.active .title {
		font-weight: 700;
	}
	.time {
		color: var(--muted);
	}
	.delete {
		color: var(--muted);
	}
</style>
