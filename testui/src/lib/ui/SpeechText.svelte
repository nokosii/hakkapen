<script lang="ts">
 import { onDestroy, getContext, untrack } from 'svelte';
 const addToDraft = getContext<((word: string) => void) | undefined>('add-to-writing-draft');
 import Icon from './Icon.svelte';
 import AnnotatedText from './AnnotatedText.svelte';
 import type { Citation } from '$lib/evidence';
 import { answerText } from './answer-text';
 import { downloadableAudio } from '$lib/audio-download';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 let { text, speak = false, dialect = 'sixian', hideSources = true, showText = true, citations = [] }: { text: string; speak?: boolean; dialect?: string; hideSources?: boolean; showText?: boolean; citations?:Citation[] } = $props();
 const clean = $derived(hideSources ? answerText(text) : text.replace(/\*/g, ''));
 const vocabulary = $derived(/^客語詞彙[：:]\s*(.+)$/s.exec(clean));
 const spoken = $derived(vocabulary ? vocabulary[1].trim() : clean);
 let selected = $state('sixian');
 $effect(() => { selected = dialect === 'hailu' ? 'hailu' : 'sixian'; });
 let busy = $state(false);
 let playing = $state(false);
 let error = $state('');
 let clips = $state<Record<string, { url: string; filename: string }>>({});
 const clip = $derived(clips[selected]);
 let controller: AbortController | null = null;
 let audio: HTMLAudioElement | null = null;
 let url = '';
 let generation = 0;
 let playedGeneration = -1;
 function stop() {
  generation++; controller?.abort(); controller = null;
  audio?.pause(); audio = null;
  if (url) URL.revokeObjectURL(url);
  url = ''; playing = false; busy = false;
 }
 function clearClips() {
  for (const clip of Object.values(clips)) URL.revokeObjectURL(clip.url);
  clips = {};
 }
 function download() {
  if (!clip) return;
  const link = document.createElement('a');
  link.href = clip.url; link.download = clip.filename;
  document.body.appendChild(link); link.click(); link.remove();
 }
 async function listen(source: string, signal: AbortSignal) {
  const player = new Audio(source); audio = player;
  busy = false; playing = true;
  await new Promise<void>((resolve, reject) => {
   const aborted = () => { cleanup(); reject(new DOMException('Stopped', 'AbortError')); };
   const cleanup = () => { player.onended = null; player.onerror = null; signal.removeEventListener('abort', aborted); };
   player.onended = () => { cleanup(); resolve(); };
   player.onerror = () => { cleanup(); reject(new Error('無法播放語音，請重試。')); };
   signal.addEventListener('abort', aborted, { once: true });
   player.play().then(() => { if (!signal.aborted && playedGeneration !== generation) { playedGeneration = generation; interactions.event('tts_played',{dialect:selected,chars:Array.from(spoken).length}); } }).catch(error => { cleanup(); reject(error); });
  });
 }
 async function play() {
  if (busy || playing) { stop(); return; }
  window.dispatchEvent(new Event('hakka-stop-reading'));
  const current = ++generation;
  controller = new AbortController();
  const signal = controller.signal;
  const voice = selected;
  error = ''; busy = true;
  try {
   if (clips[voice]) { await listen(clips[voice].url, signal); return; }
   // The API accepts at most 300 code points per request. Read long passages in order.
   const chars = Array.from(spoken);
   const parts: Blob[] = [];
   for (let i = 0; i < chars.length; i += 250) {
    busy = true;
    const response = await fetch('/testui/speech', { method: 'POST', signal,
     headers: { 'Content-Type': 'application/json' },
     body: JSON.stringify({ text: chars.slice(i, i + 250).join(''), dialect: voice }) });
    if (!response.ok) {
     const failure = await response.json().catch(() => ({}));
     if (failure.error === 'speech_unauthorized') throw new Error('客語朗讀服務授權失敗，請更新語音服務金鑰。');
     if (failure.error === 'speech_not_configured') throw new Error('客語朗讀服務尚未設定語音金鑰。');
     throw new Error('客語朗讀暫時無法使用，請稍後重試。');
    }
    const blob = await response.blob();
    if (current !== generation) return;
    parts.push(blob);
    if (i + 250 >= chars.length) {
     const complete = await downloadableAudio(parts);
     if (current !== generation) return;
     const name = Array.from(spoken.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '').trim()).slice(0, 18).join('') || '客語';
     const extension = complete.type.includes('wav') ? 'wav' : 'mp3';
     clips = { ...clips, [voice]: { url: URL.createObjectURL(complete), filename: `客語朗讀-${voice === 'hailu' ? '海陸' : '四縣'}-${name}.${extension}` } };
    }
    url = URL.createObjectURL(blob);
    await listen(url, signal);
    URL.revokeObjectURL(url); url = '';
   }
  } catch (e) {
   if (!signal.aborted && current === generation) error = e instanceof Error ? e.message : '朗讀失敗，請重試。';
  } finally { if (current === generation) stop(); }
 }
 $effect(() => { window.addEventListener('hakka-stop-reading', stop); return () => window.removeEventListener('hakka-stop-reading', stop); });
 $effect(() => { void spoken; untrack(() => { stop(); clearClips(); }); });
 $effect(() => { if (!speak) untrack(stop); });
 onDestroy(() => { stop(); clearClips(); });
</script>

<div class="passage">
 {#if showText}{#if vocabulary && !citations.length}<p class="text">客語詞彙：<strong>{vocabulary[1]}</strong></p>{:else}<AnnotatedText text={clean} {citations} />{/if}{/if}
 {#if speak && clean.trim()}
  <div class="reading">
   <small>合成語音</small>
   <button type="button" class="ghost" onclick={play} aria-label={busy || playing ? '停止朗讀' : '以客語朗讀此段'}><Icon name={busy || playing ? 'stop' : 'volume'} size={18} />{busy ? '準備中・停止' : playing ? '停止朗讀' : '客語朗讀'}</button>
   <select aria-label="朗讀腔調" bind:value={selected} disabled={busy || playing}><option value="sixian">四縣</option><option value="hailu">海陸</option></select>
   <button type="button" class="ghost" onclick={download} disabled={!clip} aria-label="下載此段客語音檔" title={clip ? '下載已產生的音檔' : '先按客語朗讀，完整音檔產生後即可下載'}><Icon name="download" size={18} />下載音檔</button>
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
