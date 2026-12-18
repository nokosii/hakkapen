<script lang="ts">
	import Icon from './Icon.svelte';

	let {
		disabled,
		canStop,
		stopping,
		onSend,
		onStop,
		text = $bindable('')
	}: { disabled: boolean; canStop: boolean; stopping: boolean; onSend: (text: string) => void; onStop: () => void; text?: string } = $props();

	function send() {
		if (!text.trim() || disabled) return;
		onSend(text);
		text = '';
	}
	function onKey(event: KeyboardEvent) {
		if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
			event.preventDefault();
			send();
		}
	}
</script>

<form
	class="composer"
	onsubmit={(event) => {
		event.preventDefault();
		send();
	}}
>
	<label for="message" class="sr-only">訊息</label>
	<textarea id="message" rows="1" bind:value={text} onkeydown={onKey} placeholder="寫下想表達的意思，找一個合適的客語說法…" {disabled} data-testid="message-input"></textarea>
	{#if canStop}
		<button type="button" class="danger" onclick={onStop} disabled={stopping} data-testid="stop"><Icon name="stop" />{stopping ? '停止中' : '停止'}</button>
	{/if}
	<button type="submit" class="primary" disabled={disabled || !text.trim()} data-testid="send"><Icon name="send" />送出</button>
</form>

<style>
	.composer {
		max-width: 860px;
		width: 100%;
		margin: 0 auto;
		display: flex;
		align-items: flex-end;
		gap: 8px;
		padding: 8px 16px 16px;
	}
	textarea {
		flex: 1;
		resize: none;
		field-sizing: content;
		max-height: 40dvh;
		line-height: 1.6;
	}
</style>
