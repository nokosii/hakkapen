<script lang="ts">
 import { onDestroy, getContext } from 'svelte';
 const addToDraft = getContext<((word: string) => void) | undefined>('add-to-writing-draft');
 import Icon from './Icon.svelte';
 import { answerText } from './answer-text';
 let { text, speak = false, dialect = 'sixian', hideSources = true, showText = true }: { text: string; speak?: boolean; dialect?: string; hideSources?: boolean; showText?: boolean } = $props();
 const clean = $derived(hideSources ? answerText(text) : text.replace(/\*/g, ''));
 const vocabulary = $derived(/^客語詞彙[：:]\s*(.+)$/s.exec(clean));
 const spoken = $derived(vocabulary ? vocabulary[1].trim() : clean);
 let selected = $state('sixian');
 $effect(() => { selected = dialect === 'hailu' ? 'hailu' : 'sixian'; });
 let busy = $state(false);
 let playing = $state(false);
 let error = $state('');
 let controller: AbortController | null = null;
 let audio: HTMLAudioElement | null = null;
 let url = '';
 let generation = 0;
 function stop() {
  generation++; controller?.abort(); controller = null;
  audio?.pause(); audio = null;
  if (url) URL.revokeObjectURL(url);
  url = ''; playing = false; busy = false;
 }
 async function play() {
  if (busy || playing) { stop(); return; }
  window.dispatchEvent(new Event('hakka-stop-reading'));
  const current = ++generation;
  controller = new AbortController();
  const signal = controller.signal;
  error = ''; busy = true;
  try {
   // The API accepts at most 300 code points per request. Read long passages in order.
   const chars = Array.from(spoken);
   for (let i = 0; i < chars.length; i += 250) {
    busy = true;
    const response = await fetch('/testui/speech', { method: 'POST', signal,
     headers: { 'Content-Type': 'application/json' },
     body: JSON.stringify({ text: chars.slice(i, i + 250).join(''), dialect: selected }) });
    if (!response.ok) {
     const failure = await response.json().catch(() => ({}));
     if (failure.error === 'speech_unauthorized') throw new Error('客語朗讀服務授權失敗，請更新語音服務金鑰。');
     if (failure.error === 'speech_not_configured') throw new Error('客語朗讀服務尚未設定語音金鑰。');
     throw new Error('客語朗讀暫時無法使用，請稍後重試。');
    }
    const blob = await response.blob();
    if (current !== generation) return;
    url = URL.createObjectURL(blob); audio = new Audio(url);
    busy = false; playing = true;
    await new Promise<void>((resolve, reject) => {
     audio!.onended = () => resolve();
     audio!.onerror = () => reject(new Error('無法播放語音，請重試。'));
     signal.addEventListener('abort', () => reject(new DOMException('Stopped', 'AbortError')), { once: true });
     audio!.play().catch(reject);
    });
    URL.revokeObjectURL(url); url = '';
   }
  } catch (e) {
   if (!signal.aborted && current === generation) error = e instanceof Error ? e.message : '朗讀失敗，請重試。';
  } finally { if (current === generation) stop(); }
 }
 $effect(() => { window.addEventListener('hakka-stop-reading', stop); return () => window.removeEventListener('hakka-stop-reading', stop); });
 $effect(() => { void text; stop(); });
 onDestroy(stop);
</script>

<div class="passage">
 {#if showText}<p class="text">{#if vocabulary}客語詞彙：<strong>{vocabulary[1]}</strong>{:else}{clean}{/if}</p>{/if}
 {#if speak && clean.trim()}
  <div class="reading">
   <button type="button" class="ghost" onclick={play} aria-label={busy || playing ? '停止朗讀' : '以客語朗讀此段'}><Icon name={busy || playing ? 'stop' : 'volume'} size={18} />{busy ? '準備中・停止' : playing ? '停止朗讀' : '客語朗讀'}</button>
   <select aria-label="朗讀腔調" bind:value={selected} disabled={busy || playing}><option value="sixian">四縣</option><option value="hailu">海陸</option></select>
   {#if vocabulary && addToDraft}<button class="ghost" onclick={() => addToDraft(spoken)} aria-label={`將${spoken}加入草稿末尾`}><Icon name="plus" size={16} />加入草稿</button>{/if}
  </div>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
 {/if}
</div>

<style>
 .text { margin:0; white-space:pre-wrap; overflow-wrap:anywhere; }
 strong { font-weight:800; }
 .reading { display:flex; align-items:center; gap:8px; margin-top:6px; color:var(--accent); flex-wrap:wrap; }
 button { padding:0 8px; }
 select { background:var(--surface); border:1px solid var(--border); border-radius:8px; min-height:44px; padding:0 8px; }
 .error { color:var(--danger); margin:4px 0; }
 .passage { margin-top:12px; }
</style>
