<script lang="ts">
	import type { LiveBlock, LiveTurn, Notice, ReplyUnit, StoredMessage } from '@aihakkalab/agent-client';
	import Badge from './Badge.svelte';
	import { INTERRUPTED, MANDARIN_UNIT, NOTICE, PHASE, shortTime, spokenLanguage, STOPPING, UNFINISHED } from './copy';
	import Icon from './Icon.svelte';
	import MessageBody from './MessageBody.svelte';
	import SpeechText from './SpeechText.svelte';
 import AnswerDetails from './AnswerDetails.svelte';
 import type { Evidence } from '$lib/evidence';
 import {replyLanguage} from '$lib/evidence';

	let {
		history,
		loaded,
		hasOlder,
		turns,
		notices,
		stoppingId,
		interrupted = [],
		onLoadOlder
	}: {
		history: StoredMessage[];
		loaded: boolean;
		hasOlder: boolean;
		turns: LiveTurn[];
		notices: Notice[];
		stoppingId: string | null;
		/** Voice replies whose playback the user's speech cut. */
		interrupted?: string[];
		onLoadOlder: () => void;
	} = $props();

	/** Queued turns are listed in the queue panel, not here. */
	const shown = $derived(turns.filter((turn) => turn.status !== 'queued'));
	const noticesAfter = (id: string | null) => notices.filter((notice) => notice.afterMessageId === id);
	const textOf = (message: StoredMessage) =>
		typeof message.content === 'string'
			? message.content
			: message.content.map((block) => (block.type === 'text' && typeof block.text === 'string' ? block.text : '')).join('');
	/**
	 * A running message is stored when its run starts, so a history reload during the run already shows it:
	 * skip the live copy then.
	 */
	const stored = $derived.by(() => {
		const last = history.at(-1);
		return last?.role === 'user' ? textOf(last) : null;
	});
	const visible = (message: StoredMessage) =>
		typeof message.content === 'string' || message.content.some((block) => block.type !== 'hint');

	/** How much the last live block has grown, so the view follows streaming text and tool content. */
	const growth = (block: LiveBlock | undefined) =>
		block?.kind === 'text' ? block.text.length : block?.kind === 'tool' ? block.arguments.length + block.result.length : 0;

	let scroller: HTMLDivElement | undefined = $state();
	let pinned = true;
	function onScroll() {
		if (!scroller) return;
		pinned = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
	}
	$effect(() => {
		// Follow new content while the reader is at the bottom.
		void history.length;
		void shown.map((turn) => turn.blocks.length + growth(turn.blocks.at(-1)));
		void notices.length;
		if (scroller && pinned) queueMicrotask(() => scroller && (scroller.scrollTop = scroller.scrollHeight));
	});
</script>

{#snippet notice(item: Notice)}
	<div class="notice" data-testid="notice" data-outcome={item.outcome}>
		<Badge of={item.outcome === 'cancelled' && interrupted.includes(item.requestId) ? INTERRUPTED : NOTICE[item.outcome]} />
		<span class="quote">「{item.text}」</span>
	</div>
{/snippet}

<!-- A scrollable region must be reachable by keyboard (WCAG 2.1.1, axe scrollable-region-focusable). -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div class="scroller" bind:this={scroller} onscroll={onScroll} tabindex="0" role="region" aria-label="對話內容" data-testid="transcript">
	<div class="inner">
		{#if hasOlder}
			<button class="older" onclick={onLoadOlder}><Icon name="up" />載入較早的訊息</button>
		{/if}
		{#if loaded && history.length === 0 && shown.length === 0 && notices.length === 0}
			<p class="empty">還沒有訊息</p>
		{/if}
		{#each noticesAfter(null) as item (item.requestId)}{@render notice(item)}{/each}
		{#each history as message (message.id)}
			{#if visible(message)}
				<article class="msg {message.role === 'user' ? 'user' : 'assistant'}" data-testid="history-message" data-role={message.role}>
					<div class="bubble">
						<MessageBody speak={message.role === 'assistant'} citations={(message as unknown as Evidence).citations} language={replyLanguage(message as unknown as Evidence,textOf(message))} dialect={(message as unknown as Evidence).pinyin?.dialect} content={message.content} units={Array.isArray(message.units) ? (message.units as ReplyUnit[]) : null} />
      {#if message.role === 'assistant'}<AnswerDetails data={message as unknown as Evidence} messageId={message.id} text={textOf(message)} />{/if}
					</div>
					<div class="meta">
						<span>{shortTime(message.created_at)}</span>
						{#if message.role === 'assistant' && message.finished_reason && message.finished_reason !== 'completed'}
							<Badge of={UNFINISHED} />
						{/if}
					</div>
				</article>
			{/if}
			{#each noticesAfter(message.id) as item (item.requestId)}{@render notice(item)}{/each}
		{/each}
		{#each shown as turn (turn.requestId)}
			{#if !(turn === shown[0] && stored === turn.text)}
				<article class="msg user" data-testid="live-user" data-origin={turn.origin}>
					<div class="bubble"><p class="text">{turn.text.replace(/\*/g, '')}</p></div>
					{#if turn.origin === 'voice'}
						<div class="meta"><span class="spoken"><Icon name="mic" size={18} />{spokenLanguage(turn.language)}</span></div>
					{/if}
				</article>
			{/if}
			<article class="msg assistant live" data-testid="live-reply" data-phase={turn.phase} data-status={turn.status}>
				<div class="bubble">
					{#each turn.blocks as block, index (index)}
						{#if block.kind === 'text' && block.unit?.label}
							<div class="zh-unit" data-testid="mandarin-unit"><Badge of={MANDARIN_UNIT(block.unit.label)} /><SpeechText text={block.text} /></div>
						{:else if block.kind === 'text'}
							<SpeechText text={block.text} speak={turn.phase === 'done' && block.unit?.language === 'hak' && !block.unit?.label} dialect={block.unit?.dialect} />
						{/if}
					{/each}
					{#if !turn.blocks.some((block) => block.kind === 'text' && block.text.trim())}<span class="dots" aria-label="等待回覆">●●●</span>{/if}
					{#if turn.gap}<p class="muted">部分內容較大，答完後補上</p>{/if}
				</div>
				<div class="meta">
					{#if stoppingId === turn.requestId}
						<Badge of={STOPPING} testid="stopping" />
					{:else if interrupted.includes(turn.requestId)}
						<Badge of={INTERRUPTED} testid="turn-interrupted" />
					{:else}
						<Badge of={PHASE[turn.phase]} testid="turn-phase" />
					{/if}
				</div>
			</article>
		{/each}
	</div>
</div>

<style>
	.scroller {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
	}
	.inner {
		max-width: 860px;
		margin: 0 auto;
		padding: 16px;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.older {
		align-self: center;
	}
	.empty {
		color: var(--muted);
		text-align: center;
		margin: 24px 0;
	}
	.msg {
		display: flex;
		flex-direction: column;
		gap: 4px;
		max-width: min(680px, 88%);
	}
	.msg.user {
		align-self: flex-end;
		align-items: flex-end;
	}
	.msg.assistant {
		align-self: flex-start;
	}
	.bubble {
		padding: 8px 12px;
		border-radius: var(--radius-m);
		background: var(--surface);
		border: 1px solid var(--border);
		min-width: 0;
		max-width: 100%;
	}
	.user .bubble {
		background: var(--user-bubble);
		border-color: transparent;
	}
	.live .bubble {
		border-style: dashed;
	}
	.text {
		margin: 0;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.spoken {
		display: inline-flex;
		align-items: center;
		gap: 4px;
	}
	.zh-unit {
		background: var(--warn-soft);
		border-radius: var(--radius-s);
		padding: 0 4px;
	}
	.meta {
		display: flex;
		align-items: center;
		gap: 8px;
		color: var(--muted);
		flex-wrap: wrap;
	}
	.muted {
		color: var(--muted);
		margin: 4px 0 0;
	}
	.dots {
		color: var(--muted);
		letter-spacing: 2px;
		animation: pulse 1.2s ease-in-out infinite;
	}
	@keyframes pulse {
		50% { opacity: 0.35; }
	}
	.notice {
		align-self: center;
		display: flex;
		align-items: center;
		gap: 8px;
		max-width: 100%;
		color: var(--muted);
	}
	.quote {
		min-width: 0;
		overflow: hidden;
		overflow-wrap: anywhere;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
	}
</style>
