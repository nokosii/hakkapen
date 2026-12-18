<script lang="ts">
	import { formatToolData } from '@aihakkalab/agent-client';
	import Badge from './Badge.svelte';
	import { CONTENT_DEFERRED, type Label } from './copy';
	import Icon from './Icon.svelte';
	import SourcePanel from './SourcePanel.svelte';
 import { RETRIEVAL_TOOL, REVIEW_TOOLS } from '$lib/rag-candidates';

	/**
	 * One tool block, as stored in history or built live: the call's input (`call`) or the tool's output
	 * (`result`). Data that is JSON shows as YAML; text and arguments still streaming show as received.
	 * `status`: only live cards have one. `truncated`: the live event left content out; history has it.
	 */
	let {
		kind,
		name,
		data,
		status = null,
		truncated = false,
		complete = true
	}: {
		kind: 'call' | 'result';
		name: string;
		data: unknown;
		status?: Label | null;
		truncated?: boolean;
		/** Live: the content is all here. Until then it is shown as received, never reformatted half-way. */
		complete?: boolean;
	} = $props();
	const shown = $derived(complete ? formatToolData(data) : typeof data === 'string' ? data : formatToolData(data));
</script>

{#if kind === 'result' && REVIEW_TOOLS.has(name) && complete}
 <SourcePanel {data} {name} />
{/if}

<details class="tool" data-testid={kind === 'call' ? 'tool-call' : 'tool-result'} data-live={status ? 'true' : undefined}>
	<summary>
		<Icon name={kind === 'call' ? 'tool' : 'check'} size={18} />
		<span class="title">{name === RETRIEVAL_TOOL ? (kind === 'result' ? '資料來源明細' : '查詢客語資料庫') : (name || '工具') + (kind === 'result' ? ' 結果' : '')}</span>
		{#if status}<span class="state"><Badge of={status} /></span>{/if}
	</summary>
	{#if truncated}<p class="note"><Icon name="info" size={18} />{CONTENT_DEFERRED}</p>{/if}
	{#if shown}
		<pre>{shown}</pre>
	{:else if !truncated}
		<p class="note">{!complete ? '內容傳送中…' : kind === 'call' ? '沒有參數' : '沒有內容'}</p>
	{/if}
</details>

<style>
	.tool {
		margin: 4px 0;
		border: 1px solid var(--border);
		border-radius: var(--radius-s);
		padding: 0 8px;
		background: var(--surface-2);
	}
	summary {
		min-height: 44px;
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 0 8px;
		cursor: pointer;
		color: var(--muted);
	}
	/* The state never breaks across lines; on a narrow screen it drops below the name instead. */
	.state {
		flex: none;
		white-space: nowrap;
	}
	.title {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	pre {
		margin: 0 0 8px;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		font-size: 16px;
	}
	.note {
		display: flex;
		align-items: center;
		gap: 4px;
		margin: 0 0 8px;
		color: var(--muted);
	}
</style>
