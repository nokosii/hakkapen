<script lang="ts">
	import { VOICE_LANGUAGES, type VoiceLanguage, type VoiceState } from '@aihakkalab/agent-client';
	import Badge from './Badge.svelte';
	import { BARGE_IN, BARGE_IN_SHOWN_MS, MANDARIN_UNIT, spokenLanguage, VOICE_CONTROLS as C, VOICE_END, VOICE_LANGUAGE_LABEL, VOICE_PHASE, voiceErrorText } from './copy';
	import Icon from './Icon.svelte';

	let {
		voice,
		onStart,
		onStop,
		onLanguage,
		onMicrophone,
		onResumeAudio,
		onClearError
	}: {
		voice: VoiceState;
		onStart: () => void;
		onStop: () => void;
		onLanguage: (language: VoiceLanguage) => void;
		onMicrophone: (on: boolean) => void;
		onResumeAudio: () => void;
		onClearError: () => void;
	} = $props();

	const active = $derived(voice.phase !== 'off' && voice.phase !== 'ended');
	const ended = $derived(voice.phase === 'ended');
	/** The barge-in mark stays a few seconds after the reply was cut. */
	let bargedIn = $state(false);
	$effect(() => {
		const at = voice.bargeIn?.at;
		if (at === undefined) {
			bargedIn = false;
			return;
		}
		const left = at + BARGE_IN_SHOWN_MS - Date.now();
		bargedIn = left > 0;
		if (left <= 0) return;
		const timer = setTimeout(() => (bargedIn = false), left);
		return () => clearTimeout(timer);
	});
	/** The button shows the microphone's state; its name says what pressing it does. */
	const micToggle = $derived(voice.micWanted ? { label: C.micOff, icon: 'mic' } : { label: C.micOn, icon: 'mic-off' });
</script>

<section class="voice" class:on={active} aria-label="語音" data-testid="voice-panel" data-phase={voice.phase} data-interrupted={voice.interrupted.length}>
	{#if active}
		<div class="status" role="status" aria-live="polite">
			<Badge of={VOICE_PHASE[voice.phase]} testid="voice-phase" />
			{#if bargedIn}<Badge of={BARGE_IN} testid="barge-in" />{/if}
		</div>
		{#if active && ((voice.heard && !voice.utterance) || voice.speakingUnit)}
			<div class="captions" data-testid="voice-captions">
				{#if voice.heard && !voice.utterance}
					<p class="caption you" data-testid="caption-heard">
						<Icon name="mic" size={18} />
						<span class="tag">{spokenLanguage(voice.heard.language)}</span>
						<span class="said">{voice.heard.text}</span>
					</p>
				{/if}
				{#if voice.speakingUnit}
					<p class="caption reply" data-testid="caption-speaking" data-language={voice.speakingUnit.language}>
						<Icon name="volume" size={18} />
						{#if voice.speakingUnit.label}<Badge of={MANDARIN_UNIT(voice.speakingUnit.label)} testid="caption-label" />{/if}
						<span class="said">{voice.speakingUnit.text}</span>
					</p>
				{/if}
			</div>
		{/if}
	{/if}

	{#if voice.error}
		<div class="problem" role="alert" data-testid="voice-error" data-kind={voice.error.kind}>
			<Icon name="alert" /><span>{voiceErrorText(voice.error.kind)}</span>
			<button class="ghost" aria-label={C.dismiss} onclick={onClearError}><Icon name="close" /></button>
		</div>
	{:else if ended && voice.ended && VOICE_END[voice.ended]}
		<div class="problem" role="alert" data-testid="voice-ended" data-reason={voice.ended}>
			<Icon name="alert" /><span>{VOICE_END[voice.ended]}</span>
		</div>
	{/if}
	{#if active && voice.audioBlocked}
		<button class="primary wide" onclick={onResumeAudio} data-testid="resume-audio"><Icon name="volume" />{C.playAudio}</button>
	{/if}

	<div class="controls">
		<div class="languages" role="radiogroup" aria-label={C.languages} data-testid="voice-language" aria-busy={voice.languageStatus === 'sending'}>
			{#each VOICE_LANGUAGES as language (language)}
				<button
					role="radio"
					aria-checked={voice.language === language}
					class:chosen={voice.language === language}
					onclick={() => onLanguage(language)}
					data-testid="voice-language-{language}"
					data-status={voice.language === language ? voice.languageStatus : undefined}
				>
					{VOICE_LANGUAGE_LABEL[language]}
					{#if voice.language === language && voice.languageStatus === 'sending'}<span class="pending" aria-label={C.switching}></span>{/if}
				</button>
			{/each}
		</div>
		{#if active}
			<button class="mic" class:off={!voice.micWanted} onclick={() => onMicrophone(!voice.micWanted)} aria-label={micToggle.label} title={micToggle.label} aria-pressed={!voice.micWanted} data-testid="voice-mic"><Icon name={micToggle.icon} /></button>
			<button class="danger" onclick={onStop} data-testid="voice-stop"><Icon name="phone-off" />{C.stop}</button>
		{:else}
			<button class="primary" onclick={onStart} disabled={voice.phase === 'connecting'} data-testid="voice-start"><Icon name="mic" />{ended ? C.restart : C.start}</button>
		{/if}
	</div>
</section>

<style>
	.voice {
		max-width: 860px;
		width: 100%;
		margin: 8px auto 0;
		padding: 0 16px;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.voice.on {
		padding-top: 8px;
		border-top: 1px solid var(--border);
	}
	.status {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}
	.captions {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.caption {
		margin: 0;
		display: flex;
		align-items: flex-start;
		gap: 8px;
		min-width: 0;
	}
	.caption :global(svg) {
		flex: none;
		margin-top: 4px;
		color: var(--muted);
	}
	.caption.reply {
		flex-wrap: wrap;
	}
	.said {
		flex: 1 1 12em;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.tag {
		flex: none;
		padding: 0 8px;
		border-radius: 999px;
		background: var(--surface-2);
		color: var(--muted);
	}
	@keyframes pulse {
		50% { opacity: 0.35; }
	}
	.problem {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 0 0 0 12px;
		min-height: 44px;
		border-radius: var(--radius-s);
		background: var(--danger-soft);
		color: var(--danger);
	}
	.problem span {
		flex: 1;
		min-width: 0;
	}
	.controls {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}
	.languages {
		display: inline-flex;
		border: 1px solid var(--border);
		border-radius: var(--radius-s);
		background: var(--surface);
		overflow: hidden;
	}
	.languages button {
		border: 0;
		border-radius: 0;
		background: transparent;
		min-width: 60px;
		position: relative;
	}
	.languages button + button {
		border-left: 1px solid var(--border);
	}
	.languages button.chosen {
		background: var(--accent);
		color: var(--accent-text);
		font-weight: 700;
	}
	.pending {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: currentColor;
		animation: pulse 0.8s ease-in-out infinite;
	}
	.mic.off {
		color: var(--warn);
		border-color: var(--warn);
	}
	.controls .primary,
	.controls .danger {
		margin-left: auto;
	}
	.mic {
		margin-left: auto;
	}
	.mic + .danger {
		margin-left: 0;
	}
	.wide {
		align-self: flex-start;
	}
	@media (max-width: 899px) {
		.languages {
			flex: 1 1 100%;
		}
		.languages button {
			flex: 1;
			min-width: 0;
		}
		.mic {
			margin-left: 0;
		}
		.controls .primary,
		.controls .danger {
			flex: 1;
		}
	}
</style>
