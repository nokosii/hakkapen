<script lang="ts">
 import { buildWritingPrompt, writingUses, type WritingUse } from '$lib/writing-prompts';
 let { onSuggest, scope = 'conversation', userId }: { onSuggest: (text: string) => void; scope?: string; userId?: string } = $props();
 let task = $state<WritingUse>('vocabulary');
 let dialect = $state<'四縣' | '海陸'>('四縣');
 let depth = $state<'簡明說明' | '比較用法' | '研究整理'>('簡明說明');
 let direction = $state<'華語轉客語' | '客語轉華語'>('華語轉客語');
 let language = $state<'客語文章' | '保留客家生活感的華語文章'>('客語文章');
 let contexts = $state<Record<string, string>>({}); let audience = $state('');
 const context = $derived(contexts[task] ?? '');
 let materials = $state<Record<string, string>>({});
 let previews = $state<Record<string, string>>({});
 let copied = $state('');
 let loadedKey = $state('');
 let storageError = $state(false);
 const storageKey = $derived(userId ? `hakkagpt-scenario-v1:${userId}:${scope}` : '');
 $effect(() => {
  const key = storageKey;
  if (!key) return;
  try {
   const saved = JSON.parse(localStorage.getItem(key) ?? '{}');
   const savedTask: WritingUse = writingUses.some(use => use.id === saved.task) ? saved.task : 'vocabulary';
   task = savedTask;
   dialect = saved.dialect === '海陸' ? '海陸' : '四縣';
   depth = saved.depth === '比較用法' || saved.depth === '研究整理' ? saved.depth : '簡明說明';
   direction = saved.direction === '客語轉華語' ? '客語轉華語' : '華語轉客語';
   language = saved.language === '保留客家生活感的華語文章' ? saved.language : '客語文章';
   audience = typeof saved.audience === 'string' ? saved.audience : '';
   const strings = (value: unknown): Record<string, string> => value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).filter(([, text]) => typeof text === 'string')) : {};
   const savedContexts = strings(saved.contexts);
   if (!saved.contexts && typeof saved.context === 'string') savedContexts[savedTask] = saved.context;
   contexts = savedContexts;
   materials = strings(saved.materials); previews = strings(saved.previews); storageError = false;
  } catch { storageError = true; }
  loadedKey = key;
 });
 $effect(() => {
  if (!storageKey || loadedKey !== storageKey) return;
  try { localStorage.setItem(storageKey, JSON.stringify({ task, dialect, depth, direction, language, contexts, audience, materials, previews })); }
  catch { storageError = true; }
 });
 const active = $derived(writingUses.find(use => use.id === task)!);
 const content = $derived(materials[task] ?? '');
 const generated = $derived(buildWritingPrompt({ task, dialect, depth, direction, language, context, audience, content }));
 const prompt = $derived(previews[task] ?? generated);
 function update(value: string) { materials[task] = value; delete previews[task]; copied = ''; }
 function choose(value: WritingUse) { task = value; copied = ''; }
 function settingsChanged() { previews = {}; copied = ''; }
 function updateContext(value: string) { contexts[task] = value; delete previews[task]; copied = ''; }
 async function copy() {
  try { await navigator.clipboard.writeText(prompt); copied = '已複製提示詞'; }
  catch { copied = '請選取提示詞文字後複製'; }
 }
</script>

<section class="prompt-workbench" aria-label="HakkaGPT八種用法" data-testid="prompt-workbench">
 <div class="heading"><span class="step">01 · 選擇用途</span><h3>今天想用 HakkaGPT 做什麼？</h3><p>選一種用途，填入腔調、情境與內容，再預覽你的提示詞。</p></div>
 <div class="uses" role="group" aria-label="八種用法">
  {#each writingUses as use}<button type="button" aria-pressed={task === use.id} class:chosen={task === use.id} onclick={() => choose(use.id)} data-testid={'use-' + use.id}><strong>{use.title}</strong><span>{use.detail}</span></button>{/each}
 </div>
 <div class="builder">
  <div class="fields">
   <span class="step">02 · 填寫腔調、情境與內容</span>
   <h4>{active.title}</h4>
   <div class="settings">
    <label for={scope + '-dialect'}>客語腔調<select id={scope + '-dialect'} aria-label="客語腔調" bind:value={dialect} onchange={settingsChanged}><option>四縣</option><option>海陸</option></select></label>
    <label for={scope + '-depth'}>回答深度<select id={scope + '-depth'} aria-label="回答深度" bind:value={depth} onchange={settingsChanged}><option>簡明說明</option><option>比較用法</option><option>研究整理</option></select></label>
   </div>
   {#if task === 'sentence' || task === 'daily'}<label for={scope + '-direction'}>翻譯方向<select id={scope + '-direction'} aria-label="翻譯方向" bind:value={direction} onchange={settingsChanged}><option>華語轉客語</option><option>客語轉華語</option></select></label>{/if}
   {#if task === 'literature'}<label for={scope + '-language'}>文章語言<select id={scope + '-language'} aria-label="文章語言" bind:value={language} onchange={settingsChanged}><option>客語文章</option><option>保留客家生活感的華語文章</option></select></label>{/if}
   <div class="context-label">
    <div class="material-label"><label for={scope + '-context'}>情境（選填）</label><button type="button" class="ghost example" disabled={!!context.trim()} onclick={() => updateContext(active.contextExample)}>填入情境範例</button></div>
    <input id={scope + '-context'} value={context} oninput={event => updateContext(event.currentTarget.value)} placeholder={'例如：' + active.contextExample} aria-describedby={scope + '-context-hint'} />
    <p class="hint" id={scope + '-context-hint'}>{active.contextHint}</p>
   </div>
   <div class="material-label"><label for={scope + '-material'}>{active.label}</label><button type="button" class="ghost example" disabled={!!content.trim()} onclick={() => update(active.example)}>填入範例</button></div>
   <textarea id={scope + '-material'} rows="4" value={content} oninput={event => update(event.currentTarget.value)} placeholder={active.example} data-testid="prompt-material"></textarea>
   <details><summary>補充讀者或說話對象</summary><label for={scope + '-audience'}>寫給誰看，或是誰對誰說？<input id={scope + '-audience'} bind:value={audience} oninput={settingsChanged} placeholder="例如：熟悉客語的家人" /></label></details>
  </div>
  <div class="preview">
   <span class="step">03 · 預覽後帶入對話</span>
   <label for={scope + '-preview'}>提示詞預覽，可直接修改</label>
   <textarea id={scope + '-preview'} rows="12" value={prompt} oninput={event => { previews[task] = event.currentTarget.value; copied = ''; }} placeholder="填入內容後，這裡會出現完整提示詞。" data-testid="prompt-preview"></textarea>
   <div class="actions"><button type="button" disabled={!content.trim() || !prompt.trim()} onclick={copy}>複製提示詞</button><button type="button" class="primary" disabled={!content.trim() || !prompt.trim()} onclick={() => onSuggest(prompt)} data-testid="prepare-prompt">帶入對話框</button></div>
   <p class="hint">帶入後可以繼續修改，按「送出」才開始查詢。腔調與回答深度會寫入本次提示詞。</p><p class="status" role="status">{copied}</p>
   {#if userId}<p class="hint">{storageError ? '此瀏覽器無法儲存表單，離開前請複製提示詞。' : '表單內容自動保存在此瀏覽器。'}</p>{/if}
  </div>
 </div>
</section>

<style>
 .step {display:block;font-size:13px;letter-spacing:1px;color:var(--accent);margin-bottom:8px;font-weight:650;}.context-label {margin-top:14px;}
 .prompt-workbench {width:100%;max-width:1100px;margin:0 auto;}h3 {margin:0;font-size:24px;line-height:1.5;}h4 {font-size:20px;margin:0 0 16px;}.heading p {margin:8px 0 22px;color:var(--muted);}.uses {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;}.uses button {padding:15px;text-align:left;align-items:flex-start;justify-content:flex-start;flex-direction:column;white-space:normal;gap:5px;}.uses strong {font-size:16px;}.uses span {font-size:13px;color:var(--muted);line-height:1.7;}.uses .chosen {border-color:var(--accent);background:var(--accent-soft);box-shadow:inset 0 0 0 1px var(--accent);}.uses button:focus-visible {outline:3px solid var(--accent);outline-offset:3px;}
 .builder {display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:28px;border:1px solid var(--border);background:var(--surface);border-radius:var(--radius-m);margin-top:20px;padding:24px;}.fields,.preview {min-width:0;}.settings {display:grid;grid-template-columns:1fr 1fr;gap:12px;}label {display:block;font-size:14px;font-weight:650;margin-bottom:8px;}select,input,textarea {width:100%;min-width:0;background:var(--bg);line-height:1.7;}select,input {min-height:44px;padding:8px 10px;border:1px solid var(--border);border-radius:var(--radius-s);margin-top:6px;}textarea {resize:vertical;font-size:15px;padding:12px;}.material-label {display:flex;justify-content:space-between;gap:10px;align-items:center;margin-top:8px;}.material-label label {margin:0;}.example {font-size:13px;}.preview textarea {min-height:325px;}.actions {display:flex;flex-wrap:wrap;gap:10px;justify-content:flex-end;margin-top:12px;}.hint,.status {font-size:13px;color:var(--muted);line-height:1.7;margin:10px 0 0;}.status:empty {display:none;}details {margin-top:14px;}summary {cursor:pointer;font-size:14px;color:var(--accent);padding:8px 0;}details label {margin-top:10px;}
 @media(max-width:1000px){.uses {grid-template-columns:repeat(2,minmax(0,1fr));}.builder {gap:20px;padding:20px;}}
 @media(max-width:650px){.builder {grid-template-columns:1fr;padding:16px;}.uses {gap:8px;}.uses button {padding:12px;}.uses span {font-size:12px;}.preview textarea {min-height:280px;}.actions button {flex:1;}h3 {font-size:21px;}}
</style>
