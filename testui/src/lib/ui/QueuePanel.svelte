<script lang="ts">
	import type { PendingRequest } from '@aihakkalab/agent-client';
	import Icon from './Icon.svelte';

	let { queue, busy, onPromote }: { queue: PendingRequest[]; busy: string | null; onPromote: (requestId: string) => void } = $props();
	const waiting = $derived(queue.filter((request) => request.status === 'queued'));
</script>

{#if waiting.length > 0}
	<section class="queue" aria-label="排隊中的訊息" data-testid="queue">
		<h2><Icon name="clock" size={18} />排隊中 {waiting.length}</h2>
		<ol>
			{#each waiting as request, index (request.request_id)}
				<li data-testid="queue-item">
					<span class="pos">{index + 1}</span>
					<span class="text">{request.text}</span>
					<button onclick={() => onPromote(request.request_id)} disabled={busy !== null} data-testid="promote"><Icon name="up" />插隊</button>
				</li>
			{/each}
		</ol>
	</section>
{/if}

<style>
	.queue {
		max-width: 860px;
		margin: 0 auto;
		width: 100%;
		padding: 8px 16px 0;
	}
	h2 {
		font-size: 16px;
		font-weight: 700;
		margin: 0 0 4px;
		display: flex;
		align-items: center;
		gap: 4px;
		color: var(--muted);
	}
	ol {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	@media (max-width: 899px) {
		ol {
			max-height: 40dvh;
			overflow-y: auto;
		}
	}
	li {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 4px 4px 12px;
		border: 1px solid var(--border);
		border-radius: var(--radius-s);
		background: var(--surface);
	}
	.pos {
		color: var(--muted);
		font-weight: 700;
	}
	.text {
		flex: 1;
		min-width: 0;
		overflow-wrap: anywhere;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
</style>
