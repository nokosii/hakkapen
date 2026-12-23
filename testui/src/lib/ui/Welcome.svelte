<script lang="ts">
 import Icon from './Icon.svelte';
 import { getContext } from 'svelte';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 import PolishPanel from './PolishPanel.svelte';
 import AIDraftPanel from './AIDraftPanel.svelte';
 import WritingScaffold from './WritingScaffold.svelte';
 import VerifiedReading from './VerifiedReading.svelte';
 let { onSuggest, userId }: { onSuggest: (text: string) => void; userId: string } = $props();
 const audiences = [
  { id: 'student', label: '學生', purpose: '把想說的，寫得更貼切', task: '作文裡想寫出人物的心情？先從一個意思，找貼切的客語熟語。', prompts: ['形容火上加油的客語有哪些', '挖東牆補西牆有哪些客語的說法'] },
  { id: 'teacher', label: '老師', purpose: '讓詞彙走進課堂與生活', task: '備課時，從生活情境切入，查詞義、聽讀音，再帶學生比較用法。', prompts: ['形容火上加油的客語有哪些', '眾庄人的籤筒是甚麼意思？'] },
  { id: 'writer', label: '文學創作者', purpose: '讓人物的聲音，有客家味', task: '寫人物對話或客庄記憶時，從情境找詞，也留意人物、年代與地方。', prompts: ['挖東牆補西牆有哪些客語的說法', '請介紹客庄「擐雞酒」的習俗'] },
  { id: 'researcher', label: '客語研究者', purpose: '從詞義出發，對照客語表達', task: '以華語釋義反查熟語，再比較相近詞的意思；腔調差異可另外提問。', prompts: ['火缽添油是甚麼意思？', '不同腔調的客語中湯圓怎麼說'] }
 ];
 let role = $state('student');
 const audience = $derived(audiences.find(a => a.id === role) ?? audiences[0]);
 let manuscript = $state('');
 let query = $state('');
 let selected = $state('');
 let loadedKey = $state('');
 let storageError = $state(false);
 let copied = $state(false);
 let previousDraft = $state<string | null>(null);
 let editor: HTMLTextAreaElement;
 const storageKey = $derived(`hakkagpt-writing-v1:${userId}`);
 $effect(() => {
  const key = storageKey;
  try {
   const saved = JSON.parse(localStorage.getItem(key) ?? '{}');
   manuscript = typeof saved.manuscript === 'string' ? saved.manuscript : '';
   previousDraft = typeof saved.previousDraft === 'string' ? saved.previousDraft : null;
   role = audiences.some(a => a.id === saved.role) ? saved.role : 'student';
   storageError = false;
  } catch { manuscript = ''; previousDraft = null; role = 'student'; storageError = true; }
  loadedKey = key;
 });
 $effect(() => {
  if (loadedKey !== storageKey) return;
  try { localStorage.setItem(storageKey, JSON.stringify({ manuscript, role, previousDraft })); }
  catch { storageError = true; }
 });
 function captureSelection() { selected = editor?.value.slice(editor.selectionStart, editor.selectionEnd).trim() ?? ''; }
 function lookUp() { if (query.trim()) onSuggest(`${query.trim()}有哪些客語的說法`); }
 function download() {
  const url = URL.createObjectURL(new Blob([manuscript], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = '我的客語草稿.txt'; link.click();
  URL.revokeObjectURL(url);
 }
 async function copyDraft() {
  try { await navigator.clipboard.writeText(manuscript); copied = true; }
  catch { copied = false; }
 }
</script>

<section class="welcome" aria-label="自由寫字桌" data-testid="writing-desk">
 <div class="workspace">
  <div class="intro">
   <div><p class="eyebrow">HAKKAGPT / 書寫與生活</p><h2>寫自己的故事，<br />也寫出客家味。</h2><p class="lead">從一個意思、一句熟語開始，讓客語成為你的文字。</p></div>
   <div class="paper-mark" aria-hidden="true"><span>一字一句</span><b>客</b><span>寫進生活</span></div>
  </div>
  <div class="audience-row"><span class="section-label">今天，我想以這個身分書寫</span><div class="audiences" aria-label="書寫身分">{#each audiences as item}<button aria-pressed={role === item.id} class:active={role === item.id} onclick={() => role = item.id}>{item.label}</button>{/each}</div></div>
  <AIDraftPanel draft={manuscript} {role} {userId} onApply={(text, mode) => { previousDraft = manuscript; manuscript = mode === 'append' && manuscript.trim() ? manuscript + '\n\n' + text : text; copied = false; }} />
  <WritingScaffold {role} {userId} {onSuggest} onInsert={text=>{previousDraft=manuscript;manuscript+=(manuscript?'\n\n':'')+text;}} />
  <div class="desk-grid">
   <section class="draft-panel" aria-labelledby="draft-heading">
    <div class="panel-heading"><div><span class="step">01 · 留下想法</span><h3 id="draft-heading">我的書寫草稿</h3></div><span class="save-state" role="status">{storageError ? '無法自動儲存，請下載草稿' : '自動保存在此瀏覽器'}</span></div>
    <label class="sr-only" for="writing-draft">書寫草稿</label>
    <textarea id="writing-draft" bind:this={editor} bind:value={manuscript} oninput={() => { copied = false; selected = ''; }} onselect={captureSelection} onkeyup={captureSelection} onpointerup={captureSelection} placeholder="今天想寫些什麼？&#10;&#10;可以先用熟悉的華語或客語，記下阿婆說過的話、一段客庄記憶，或課堂裡的靈感。&#10;&#10;遇到拿不準的說法，選取那段文字，到找詞區查詢。" data-testid="writing-draft"></textarea>
    <div class="draft-tools"><span>{Array.from(manuscript).length} 字</span><div><button class="ghost" disabled={!manuscript} onclick={copyDraft}>{copied ? '已複製' : '複製草稿'}</button><button class="ghost" disabled={!manuscript} onclick={download}>下載文字檔 <span aria-hidden="true">↓</span></button></div></div>
    <VerifiedReading text={manuscript} />
   </section>
   <aside class="lookup-panel" aria-labelledby="lookup-heading">
    <span class="step">02 · 找到貼切說法</span><h3 id="lookup-heading">這個意思，客語怎麼說？</h3><p>先找詞義相近的熟語，再決定是否適合放進你的文章。</p>
    <label for="writing-meaning">我想表達的意思</label><textarea id="writing-meaning" rows="2" bind:value={query} placeholder="例如：火上加油" data-testid="writing-meaning"></textarea>
    <button class="selection" disabled={!selected} onclick={() => query = selected}><Icon name="plus" size={16} />帶入草稿選取文字</button>
    <button class="primary lookup" disabled={!query.trim()} onclick={lookUp} data-testid="prepare-lookup">準備查詢 <span aria-hidden="true">→</span></button>
    <p class="small">問題會帶入對話輸入框，確認後再送出。</p>
    <div class="next-step"><span class="step">03 · 聽一聽，再寫進去</span><p>對照解釋，聽客語詞彙的讀音，再回到自由寫字桌調整你的句子。</p></div>
   </aside>
  </div>
  <PolishPanel draft={manuscript} {role} onApply={(text) => { previousDraft = manuscript; manuscript = text; copied = false; }} />
  {#if previousDraft !== null}<div class="restore"><span>已保留套用前的草稿。</span><button onclick={() => { interactions.event('polish_reverted',{chars:previousDraft?.length ?? 0}); manuscript = previousDraft ?? manuscript; previousDraft = null; copied = false; }} data-testid="polish-restore">還原套用前草稿</button></div>{/if}
  <section class="inspiration" aria-labelledby="inspiration-heading">
   <div class="inspiration-heading"><div><span class="step">給{audience.label}的書寫起點</span><h3 id="inspiration-heading">{audience.purpose}</h3></div><p>{audience.task}</p></div>
   <div class="prompts">{#each audience.prompts as prompt}<button onclick={() => onSuggest(prompt)}><span>{prompt}</span><span aria-hidden="true">↗</span></button>{/each}</div>
  </section>
  <details class="more"><summary>也可以從生活出發</summary><div class="prompts"><button onclick={() => onSuggest('請幫我把「我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了」翻成客語。')}>華語轉客語：我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了 <span aria-hidden="true">↗</span></button><button onclick={() => onSuggest('不同腔調的客語中湯圓怎麼說')}>與客語多熟悉一點：不同腔調的客語中湯圓怎麼說 <span aria-hidden="true">↗</span></button><button onclick={() => onSuggest('請介紹客庄「擐雞酒」的習俗')}>走進客家生活：請介紹客庄「擐雞酒」的習俗 <span aria-hidden="true">↗</span></button></div></details>
 </div>
</section>

<style>
 .restore {display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:12px;font-size:13px;color:var(--muted);}
 .welcome {flex:1;min-height:0;overflow-y:auto;padding:36px clamp(16px,3vw,48px) 28px;}.workspace {max-width:1100px;margin:0 auto;}
 .intro {display:flex;justify-content:space-between;align-items:center;gap:24px;margin-bottom:30px;}.eyebrow,.step {color:var(--accent);font-size:13px;letter-spacing:1.4px;font-weight:650;}.eyebrow {margin:0 0 14px;}
 h2 {font-family:'Noto Serif TC','PMingLiU',serif;font-size:clamp(30px,3.2vw,46px);font-weight:600;line-height:1.4;letter-spacing:2px;margin:0 0 14px;}.lead {color:var(--muted);margin:0;}
 .paper-mark {transform:rotate(5deg);border:1px solid var(--border);background:var(--surface-2);padding:18px 26px;display:flex;flex-direction:column;align-items:center;color:var(--accent);border-radius:3px;box-shadow:7px 7px 0 var(--accent-soft);}.paper-mark b {font-family:serif;font-size:64px;line-height:1.4;font-weight:500;}.paper-mark span {font-size:12px;letter-spacing:4px;}
 .audience-row {display:flex;align-items:center;gap:20px;flex-wrap:wrap;margin-bottom:22px;}.section-label {font-size:14px;color:var(--muted);}.audiences {display:flex;gap:6px;flex-wrap:wrap;}.audiences button {border-radius:24px;background:transparent;padding:0 18px;font-size:14px;}.audiences .active {background:var(--accent);border-color:var(--accent);color:var(--accent-text);}
 .desk-grid {display:grid;grid-template-columns:minmax(0,1.65fr) minmax(270px,1fr);gap:20px;}.draft-panel,.lookup-panel {border:1px solid var(--border);border-radius:var(--radius-m);background:var(--surface);min-width:0;}.panel-heading {display:flex;align-items:center;justify-content:space-between;gap:12px;padding:22px 24px 16px;}h3 {font-size:19px;line-height:1.5;margin:5px 0 0;}.save-state {font-size:12px;color:var(--muted);text-align:right;max-width:130px;}
 .draft-panel {display:flex;flex-direction:column;} #writing-draft {display:block;flex:1;min-height:280px;resize:vertical;width:100%;border:0;border-radius:0;padding:12px 24px;background:transparent;line-height:2.2;font-size:17px;}#writing-draft::placeholder {color:var(--muted);opacity:.85;}.draft-tools {border-top:1px solid var(--border);padding:10px 16px 10px 24px;display:flex;justify-content:space-between;gap:8px;align-items:center;color:var(--muted);font-size:13px;}.draft-tools > div {display:flex;}.draft-tools button {font-size:13px;padding:0 8px;}
 .lookup-panel {padding:22px 24px;background:var(--accent-soft);}.lookup-panel p {color:var(--muted);font-size:14px;line-height:1.85;margin:10px 0 18px;}.lookup-panel label {display:block;font-size:14px;font-weight:650;margin-bottom:6px;}.lookup-panel textarea {width:100%;resize:vertical;line-height:1.7;}.selection {width:100%;font-size:13px;background:transparent;border-color:transparent;justify-content:flex-start;padding-left:0;}.lookup {width:100%;margin-top:8px;justify-content:space-between;}.lookup-panel .small {font-size:12px;margin:8px 0 18px;}.next-step {border-top:1px solid var(--border);padding-top:16px;}.next-step p {margin-bottom:0;}
 .inspiration {margin-top:28px;}.inspiration-heading {display:flex;justify-content:space-between;gap:28px;align-items:center;}.inspiration-heading p {max-width:430px;color:var(--muted);font-size:14px;line-height:1.9;margin:0;}.prompts {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:16px;}.prompts button {white-space:normal;text-align:left;justify-content:space-between;padding:16px 20px;gap:20px;}.prompts button > span:first-child {min-width:0;}.prompts button:hover {background:var(--accent-soft);}.more {margin-top:24px;border-top:1px solid var(--border);padding-top:8px;}.more summary {cursor:pointer;padding:12px 0;color:var(--muted);font-size:14px;}.more .prompts {grid-template-columns:1fr;}
 @media(max-width:1100px) {.desk-grid {grid-template-columns:1fr;}.paper-mark {padding:14px 18px;}.inspiration-heading {align-items:flex-start;flex-direction:column;gap:10px;}.inspiration-heading p {max-width:none;}}
 @media(max-width:580px) {.welcome {padding-top:24px;}.intro {gap:12px;margin-bottom:24px;}.paper-mark {display:none;}.audience-row {gap:10px;}.audiences {gap:6px;}.audiences button {padding:0 12px;}.panel-heading {padding:18px 16px 10px;}#writing-draft {padding:12px 16px;min-height:280px;}.draft-tools {padding:8px 8px 8px 16px;}.lookup-panel {padding:20px 16px;}.prompts {grid-template-columns:1fr;}h2 {font-size:32px;}.save-state {max-width:100px;}.desk-grid {gap:16px;}}
</style>
