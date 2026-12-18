<script lang="ts">
	import type { Label } from './copy';
	import Icon from './Icon.svelte';
	let { of, testid }: { of: Label; testid?: string } = $props();
</script>

<span class="badge {of.tone}" data-testid={testid}>
	<Icon name={of.icon} size={18} />
	<span>{of.label}</span>
</span>

<style>
	.badge {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		padding: 0 8px;
		border-radius: 999px;
		font-size: 16px;
		line-height: 1.7;
	}
	.ok { background: var(--ok-soft); color: var(--ok); }
	.warn { background: var(--warn-soft); color: var(--warn); }
	.danger { background: var(--danger-soft); color: var(--danger); }
	.info { background: var(--accent-soft); color: var(--accent); }
</style>
