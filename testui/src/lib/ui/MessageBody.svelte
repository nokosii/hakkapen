<script lang="ts">
	import type { ContentBlock, ReplyUnit } from '@aihakkalab/agent-client';
	import Badge from './Badge.svelte';
	import { MANDARIN_UNIT } from './copy';
	import SpeechText from './SpeechText.svelte';
 import { answerText } from './answer-text';
 import type { Citation } from '$lib/evidence';

	/**
	 * Stored content: a string or blocks. Hints are notes for the model and are not shown. `units`: a Hakka voice
	 * turn's reply units (their texts begin its text blocks); a unit left in Mandarin shows its label.
	 */
	let { content, units = null, speak = false, citations = [], language, dialect }: { content: ContentBlock[] | string; units?: ReplyUnit[] | null; speak?: boolean; citations?:Citation[]; language?:string; dialect?:string } = $props();
	/** Split each text block into the units it starts with and the rest. */
	function split(text: string, from: number): { parts: { text: string; unit?: ReplyUnit }[]; used: number } {
		const parts: { text: string; unit?: ReplyUnit }[] = [];
		let rest = text;
		let used = from;
		while (units && used < units.length && units[used].text && rest.startsWith(units[used].text)) {
			parts.push({ text: units[used].text, unit: units[used] });
			rest = rest.slice(units[used].text.length);
			used += 1;
		}
		if (rest) parts.push({ text: rest });
		return { parts, used };
	}
	const pieces = $derived.by(() => {
		let used = 0;
		return blocks.map((block) => {
			if (block.type !== 'text' || !units?.length || typeof block.text !== 'string') return null;
			const result = split(block.text, used);
			used = result.used;
			return result.parts;
		});
	});
	const blocks = $derived(typeof content === 'string' ? [{ type: 'text', text: content }] : content);
	const str = (value: unknown) => (typeof value === 'string' ? value : JSON.stringify(value ?? '', null, 2));
</script>

{#each blocks as block, index (index)}
	{#if block.type === 'text' && pieces[index]}
		<div data-testid="unit-text">
			{#each pieces[index] as part, n (n)}
				{#if part.unit?.label}<Badge of={MANDARIN_UNIT(part.unit.label)} />{/if}
    <SpeechText text={part.text} {citations} hideSources={speak} speak={speak && part.unit?.language === 'hak' && !part.unit?.label} dialect={part.unit?.dialect} />
			{/each}
		</div>
	{:else if block.type === 'text'}
  {#if speak && language === 'hak' && !units?.length}
   <SpeechText text={answerText(str(block.text))} {citations} speak={true} {dialect} />
  {:else}
  {#each (speak ? answerText(str(block.text)) : str(block.text)).split(/\n\s*\n/) as paragraph, n (n)}<SpeechText text={paragraph} {citations} hideSources={speak} />{/each}
  {/if}
	{/if}
{/each}
