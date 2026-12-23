<script lang="ts">
 import { onDestroy, getContext } from 'svelte';
 import AnswerDetails from './AnswerDetails.svelte';
 import DraftSentenceReview from './DraftSentenceReview.svelte';
 import type { Evidence } from '$lib/evidence';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 import VerifiedReading from './VerifiedReading.svelte';
 let { draft, role, userId, onApply }: { draft: string; role: string; userId: string; onApply: (text: string, mode: 'append' | 'replace') => void } = $props();
 let topic = $state(''); let keywords = $state('');
 let dialect = $state<'sixian' | 'hailu'>('sixian'); let length = $state(250);
 const genreLabels = { prose: '散文', story: '故事', poetry: '新詩' };
 let genre = $state<'prose' | 'story' | 'poetry'>('prose');
 let audience = $state(''); let tone = $state('自然親切');
 let generatedSettings = $state({ genre: 'prose' as 'prose' | 'story' | 'poetry', audience: '', tone: '自然親切' });
 let preview = $state(''); let generatedDialect = $state('sixian');
 let includePinyin = $state(false); let evidence = $state<Evidence>({});
 let generatedText = $state('');
 let original = $state(''); let applied = $state(false);
 let terms = $state<{word: string; meaning: string}[]>([]); let warnings = $state<string[]>([]);
 let busy = $state(false); let error = $state(''); let copied = $state('');
 let loadedKey = $state(''); let storageError = $state(false);
 let controller: AbortController | null = null;
 const key = $derived(`hakkagpt-ai-draft-v1:${userId}`);
 const valid = $derived(!!topic.trim() && !!keywords.trim() && Array.from(topic).length <= 150 && Array.from(keywords).length <= 500 && Array.from(audience).length <= 120 && Array.from(tone).length <= 80);
 const draftChanged = $derived(!!preview && !applied && original !== draft);
 $effect(() => {
  const currentKey = key;
  try {
   const saved = JSON.parse(localStorage.getItem(currentKey) ?? '{}');
   topic = typeof saved.topic === 'string' ? saved.topic : '';
   keywords = typeof saved.keywords === 'string' ? saved.keywords : '';
   dialect = saved.dialect === 'hailu' ? 'hailu' : 'sixian';
   length = [150, 250, 400].includes(saved.length) ? saved.length : 250;
   genre = saved.genre === 'story' || saved.genre === 'poetry' ? saved.genre : 'prose';
   audience = typeof saved.audience === 'string' ? saved.audience : '';
   tone = typeof saved.tone === 'string' ? saved.tone : '自然親切';
  } catch { storageError = true; }
  loadedKey = currentKey;
 });
 $effect(() => {
  if (loadedKey !== key) return;
  try { localStorage.setItem(key, JSON.stringify({ topic, keywords, dialect, length, genre, audience, tone })); }
  catch { storageError = true; }
 });
 async function generate() {
  if (!valid || busy) return;
  controller = new AbortController(); busy = true; error = ''; preview = ''; copied = ''; applied = false;
  terms = []; warnings = []; original = draft;
  const settings = { genre, audience: audience.trim(), tone: tone.trim() || '自然親切' };
  try {
   const response = await fetch('/testui/writing/generate', { method: 'POST', signal: controller.signal,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ topic: topic.trim(), keywords: keywords.trim(), dialect, length, role, include_pinyin:includePinyin, ...interactions.meta(), ...settings }) });
   const body = await response.json();
   if (!response.ok) throw new Error(body.message || 'AI 客語草稿暫時無法產生。');
   if (typeof body.text !== 'string' || !body.text.trim()) throw new Error('未取得完整客語文稿，原稿未更動。');
   preview = body.text; generatedDialect = body.dialect; terms = body.terms ?? []; warnings = body.warnings ?? [];
   evidence = {...body,answer_source:'translation',content_language:'hak'}; generatedText=body.text;
   generatedSettings = settings;
  } catch (e) {
   if (!(e instanceof DOMException && e.name === 'AbortError')) error = e instanceof Error ? e.message : '文稿產生失敗，原稿未更動。';
  } finally { busy = false; controller = null; }
 }
 async function copy() {
  try { await navigator.clipboard.writeText(preview); copied = '已複製文稿'; }
  catch { copied = '請選取文稿文字後複製'; }
 }
 function apply(mode: 'append' | 'replace') { interactions.event('draft_inserted',{mode,chars:preview.length,role}); onApply(preview, mode); applied = true; }
 onDestroy(() => controller?.abort());
</script>

<section class="ai-draft" aria-labelledby="ai-draft-heading" data-testid="ai-draft-panel">
 <div class="heading"><div><span class="step">從靈感開始</span><h3 id="ai-draft-heading">AI 客語草稿</h3><p>給一個主題、幾個關鍵字，先寫出一份可以繼續修改的客語文稿。</p></div><span class="tag">先預覽，再帶入</span></div>
 <div class="fields"><label for="ai-draft-topic">主題<input id="ai-draft-topic" bind:value={topic} placeholder="例如：阿婆教我的一件事" data-testid="ai-draft-topic" /></label><label for="ai-draft-keywords">關鍵字<textarea id="ai-draft-keywords" bind:value={keywords} rows="2" placeholder="例如：阿婆、客庄、火上加油、先聽再說" data-testid="ai-draft-keywords"></textarea></label></div>
 <div class="writing-settings"><label for="ai-draft-genre">文體<select id="ai-draft-genre" bind:value={genre}><option value="prose">散文</option><option value="story">故事</option><option value="poetry">新詩</option></select></label><label for="ai-draft-audience">寫作對象（選填）<input id="ai-draft-audience" bind:value={audience} placeholder="例如：國小學生、客語初學者、家人" /></label><label for="ai-draft-tone">語氣<input id="ai-draft-tone" bind:value={tone} list="ai-draft-tone-options" placeholder="選擇建議或自行輸入" /><datalist id="ai-draft-tone-options"><option value="自然親切"></option><option value="溫暖感性"></option><option value="輕鬆活潑"></option><option value="沉靜抒情"></option><option value="正式莊重"></option></datalist></label></div>
 <div class="options"><label for="ai-draft-dialect">客語腔調<select id="ai-draft-dialect" bind:value={dialect}><option value="sixian">四縣</option><option value="hailu">海陸</option></select></label><label for="ai-draft-length">篇幅<select id="ai-draft-length" bind:value={length}><option value={150}>短篇 · 約 150 字</option><option value={250}>標準 · 約 250 字</option><option value={400}>長篇 · 約 400 字</option></select></label><button class="primary generate" disabled={!valid || busy} onclick={generate} data-testid="ai-draft-generate">{busy ? '正在產生客語草稿…' : '產生客語文稿'} <span aria-hidden="true">↗</span></button></div>
 <p class="hint">主題最多 150 字、關鍵字最多 500 字，會送至 HakkaGPT 與客語翻譯服務處理。篇幅為參考，完成後請確認用字與內容。</p>
 <label class="pinyin-option"><input type="checkbox" bind:checked={includePinyin} />附拼音與華語對照（未覆核拼音會明確標示）</label>
 {#if storageError}<p class="hint">此瀏覽器無法保存表單，離開前請先複製內容。</p>{/if}
 {#if busy}<div class="progress" role="status">先查熟語典、整理內容，再產生客語文稿，請稍候。<button class="ghost" onclick={() => controller?.abort()}>取消產生</button></div>{/if}
 {#if error}<p class="error" role="alert">{error}</p>{/if}
 {#if preview}
  <div class="preview-heading"><h4>客語文稿預覽</h4><span>{genreLabels[generatedSettings.genre]} · {generatedDialect === 'hailu' ? '海陸' : '四縣'} · {Array.from(preview).length} 字 · 可直接修改</span></div>
  <p class="hint">寫作對象：{generatedSettings.audience || '一般讀者'} · 語氣：{generatedSettings.tone}</p>
  {#key generatedText}<DraftSentenceReview text={generatedText} citations={evidence.citations} onChange={value=>preview=value} />{/key}
  <label class="sr-only" for="ai-draft-preview">AI 客語文稿預覽</label><textarea id="ai-draft-preview" bind:value={preview} rows="7" data-testid="ai-draft-preview"></textarea>
  <VerifiedReading text={preview} verifiedText={generatedText} language={evidence.content_language} dialect={generatedDialect} />
  <AnswerDetails data={evidence} text={preview} messageId="ai-draft-preview" />
  {#each warnings as warning}<p class="warning">{warning}</p>{/each}
  {#if terms.length}<div class="terms">{#each terms.filter(term => preview.includes(term.word)) as term}<p>客語詞彙：<strong>{term.word}</strong><br /><span>解釋：{term.meaning}</span></p>{/each}</div>{/if}
  {#if draftChanged}<p class="hint">你已更新原稿；可將文稿加在末尾，或重新產生後再取代。</p>{/if}
  <div class="actions"><button class="primary" disabled={applied || !preview.trim()} onclick={() => apply('append')} data-testid="ai-draft-append">{applied ? '已帶入草稿' : '加到草稿末尾'}</button><button disabled={applied || draftChanged || !preview.trim()} onclick={() => apply('replace')} data-testid="ai-draft-replace">取代草稿並保留原稿</button><button class="ghost" onclick={copy}>複製文稿</button></div><p class="hint" role="status">{copied}</p>
 {/if}
</section>

<style>
 .writing-settings {display:grid;grid-template-columns:.7fr 1.3fr 1fr;gap:16px;margin-top:12px;}
 .ai-draft {border:1px solid var(--border);background:var(--surface);border-radius:var(--radius-m);padding:24px;margin-bottom:24px;}.heading {display:flex;align-items:center;justify-content:space-between;gap:20px;}.step {font-size:13px;color:var(--accent);letter-spacing:1px;font-weight:650;}h3 {font-size:22px;margin:4px 0 8px;}p {font-size:14px;color:var(--muted);margin:0;line-height:1.8;}.tag {color:var(--accent);background:var(--accent-soft);font-size:13px;padding:6px 10px;border-radius:20px;white-space:nowrap;}.fields {display:grid;grid-template-columns:1fr 1.4fr;gap:16px;margin-top:20px;}label {display:block;font-size:14px;font-weight:650;}input,textarea,select {width:100%;margin-top:6px;min-width:0;}textarea {resize:vertical;line-height:1.8;}select {min-height:44px;border:1px solid var(--border);border-radius:var(--radius-s);padding:8px 10px;background:var(--surface);}.options {display:grid;grid-template-columns:1fr 1fr auto;align-items:end;gap:16px;margin-top:12px;}.generate {min-height:46px;}.hint {font-size:12px;margin-top:10px;}.progress {display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:12px;font-size:14px;color:var(--accent);}.error {color:var(--danger);margin-top:12px;}.preview-heading {display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:24px;}h4 {font-size:18px;margin:0;}.preview-heading span {font-size:13px;color:var(--muted);}#ai-draft-preview {min-height:240px;line-height:2;margin-top:12px;}.actions {display:flex;gap:10px;flex-wrap:wrap;margin-top:16px;}.terms {padding:16px;background:var(--accent-soft);border-radius:12px;margin-top:16px;}.terms p {color:var(--text);}.terms p+p {margin-top:12px;}.terms span {color:var(--muted);}.terms strong {font-weight:800;}.warning {color:var(--warn);margin-top:10px;}
 @media(max-width:650px) {.ai-draft {padding:20px 16px;}.fields,.writing-settings {grid-template-columns:1fr;}.heading {align-items:flex-start;}.tag {display:none;}.options {grid-template-columns:1fr 1fr;gap:12px;}.generate {grid-column:1/-1;width:100%;}.preview-heading {flex-direction:column;align-items:flex-start;}.actions button {flex:1;white-space:normal;}}
</style>
