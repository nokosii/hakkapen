<script lang="ts">
 import { onDestroy, getContext } from 'svelte';
 import DiffReview from './DiffReview.svelte';
 import AnswerDetails from './AnswerDetails.svelte';
 import VerifiedReading from './VerifiedReading.svelte';
 import type { Diff, Evidence } from '$lib/evidence';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 let { draft, role, onApply }: { draft: string; role: string; onApply: (text: string) => void } = $props();
 let busy = $state(false);
 let error = $state('');
 let preview = $state('');
 let original = $state('');
 let terms = $state<{word: string; meaning: string}[]>([]);
 let matched = $state(false);
 let diff = $state<Diff | null>(null); let evidence = $state<Evidence>({});
 let applied = $state(false);
 let controller: AbortController | null = null;
 const changed = $derived(!!original && original !== draft && !applied);
 async function polish() {
  if (busy || !draft.trim()) return;
  controller = new AbortController();
  busy = true; error = ''; preview = ''; terms = []; applied = false;
  original = draft;
  try {
   const response = await fetch('/testui/writing', { method: 'POST', signal: controller.signal,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ draft: original, role, ...interactions.meta() }) });
   const body = await response.json();
   if (!response.ok) throw new Error(body.message || '潤稿暫時無法使用，原稿未更動。');
   preview = body.text; terms = body.terms; matched = body.knowledge_matched;
   diff = body.diff ?? null; evidence = body;
  } catch (e) {
   if (!(e instanceof DOMException && e.name === 'AbortError')) error = e instanceof Error ? e.message : '潤稿未完成，原稿未更動。';
  } finally { busy = false; controller = null; }
 }
 onDestroy(() => controller?.abort());
</script>

<section class="polish-panel" aria-labelledby="polish-heading" data-testid="polish-panel">
 <div class="polish-heading"><div><span class="step">全文潤稿</span><h3 id="polish-heading">保留你的故事，讓文字更有客家味。</h3><p>先查熟語典，依語境融入合適的詞彙，調整全文語句與節奏。</p></div><button class="primary" disabled={busy || !draft.trim() || Array.from(draft).length > 8000} onclick={polish} data-testid="polish-start">{busy ? '正在潤稿…' : '潤飾全文'} <span aria-hidden="true">↗</span></button></div>
 <p class="hint">草稿會送至 HakkaGPT 服務潤飾，最多 8,000 字。完成後先預覽，再決定是否套用。</p>
 {#if busy}<div class="progress" role="status"><span class="pulse" aria-hidden="true"></span>先查熟語典，再潤飾全文，請稍候。<button class="ghost" onclick={() => controller?.abort()}>取消潤稿</button></div>{/if}
 {#if error}<p class="error" role="alert">{error}</p>{/if}
 {#if preview}
  <div class="preview-heading"><h4>潤稿建議</h4><span>請對照上方原稿，確認人物、事實與語意。</span></div>
  {#if diff}{#key diff}<DiffReview {diff} onChange={value => preview = value} />{/key}{/if}
  <label class="sr-only" for="polish-preview">潤稿建議，可編輯</label><textarea id="polish-preview" bind:value={preview} rows="8" data-testid="polish-preview"></textarea>
  <VerifiedReading text={preview} />
  {#if terms.length}<div class="terms"><span class="term-label">融入的客語詞彙</span>{#each terms.filter(term => preview.includes(term.word)) as term}<p>客語詞彙：<strong>{term.word}</strong><br /><span>解釋：{term.meaning}</span></p>{/each}</div>{:else}<p class="hint">{matched ? '已對照熟語詞義，本次未新增熟語，以保留原意為優先。' : '未找到適合的熟語，本次以語句潤飾為主。'}</p>{/if}
  {#if changed}<p class="error" role="status">原稿已更新，請重新潤稿，以免覆蓋新的內容。</p>{/if}
  <AnswerDetails data={evidence} text={preview} messageId="polish-preview" />
  <div class="actions"><button class="primary" disabled={changed || applied || !preview.trim()} onclick={() => { interactions.event('polish_applied',{chars:preview.length}); onApply(preview); applied = true; }} data-testid="polish-apply">{applied ? '已套用至草稿' : '套用至草稿'}</button><button class="ghost" onclick={() => { interactions.event('draft_preserved',{scope:'polish'}); preview = ''; terms = []; }}>保留原文</button></div>
 {/if}
</section>

<style>
 .polish-panel {border:1px solid var(--border);border-radius:var(--radius-m);padding:24px;margin-top:24px;background:var(--surface);}.polish-heading {display:flex;align-items:center;justify-content:space-between;gap:24px;}.step {font-size:13px;color:var(--accent);font-weight:650;letter-spacing:1px;}h3 {font-size:20px;line-height:1.6;margin:4px 0 8px;}p {margin:0;color:var(--muted);font-size:14px;}.hint {font-size:12px;line-height:1.8;margin-top:12px;}.progress {display:flex;align-items:center;gap:10px;color:var(--accent);font-size:14px;margin-top:16px;flex-wrap:wrap;}.pulse {width:8px;height:8px;border-radius:50%;background:var(--accent);}.error {color:var(--danger);margin-top:12px;}.preview-heading {display:flex;gap:12px;justify-content:space-between;align-items:center;margin-top:24px;}.preview-heading h4 {margin:0;font-size:18px;}.preview-heading span {font-size:12px;color:var(--muted);}textarea {display:block;width:100%;margin-top:12px;line-height:2;resize:vertical;min-height:260px;}.terms {background:var(--accent-soft);padding:16px;border-radius:12px;margin-top:16px;}.term-label {font-size:13px;color:var(--accent);}.terms p {margin-top:10px;color:var(--text);}.terms p span {color:var(--muted);}.terms strong {font-weight:800;}.actions {display:flex;gap:12px;margin-top:16px;}
 @media(max-width:580px) {.polish-panel {padding:20px 16px;}.polish-heading {align-items:flex-start;flex-direction:column;gap:16px;}.polish-heading button {width:100%;}.preview-heading {align-items:flex-start;flex-direction:column;gap:6px;}.actions {flex-wrap:wrap;}}
</style>
