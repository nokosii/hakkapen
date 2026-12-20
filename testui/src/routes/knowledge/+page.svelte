<script lang="ts">
 import { onMount } from 'svelte';
 interface Chunk { chunk_id:string; headword:string; meaning:string; content:string; document_name:string; sheet:string; source_row:number; }
 interface Source { source_name:string; source_rows:number; chunks:number; priority:number; }
 let question = $state('形容火上加油的客語有哪些');
 let chunks = $state<Chunk[]>([]);
 let sources = $state<Source[]>([]);
 let busy = $state(false);
 let searched = $state(false);
 let error = $state('');
 async function search() {
  if (!question.trim() || busy) return;
  busy = true; error = ''; chunks = [];
  try {
   const response = await fetch(`/testui/knowledge?${new URLSearchParams({ question })}`);
   if (!response.ok) throw new Error('本機知識庫暫時無法查詢，請確認服務已啟動。');
   const data = await response.json(); chunks = data.chunks; sources = data.sources; searched = true;
  } catch (e) { error = e instanceof Error ? e.message : '查詢失敗'; }
  finally { busy = false; }
 }
 onMount(() => { void search(); });
</script>

<svelte:head><title>台灣客家AI生態系 | HakkaGPT</title></svelte:head>
<main>
 <header><a href="/">← 回到對話</a><span>HakkaGPT · 客語熟語典查詢</span></header>
 <h1>從華語意思，找到客語說法</h1>
 <p class="intro">查詢徐兆泉客語熟語典的詞目、華語釋義與例句。</p>
 <form onsubmit={(event) => { event.preventDefault(); void search(); }}>
  <label for="knowledge-question">想查什麼？</label>
  <div class="query"><input id="knowledge-question" bind:value={question} maxlength="1000" placeholder="例如：形容火上加油的客語有哪些" /><button type="submit" class="primary" disabled={busy || !question.trim()}>{busy ? '查詢中' : '查詢知識庫'}</button></div>
 </form>
 {#if error}<p role="alert">{error}</p>{/if}
 {#if sources.length}<details><summary>已匯入 {sources.length} 份優先資料 · {sources.reduce((sum, source) => sum + source.source_rows, 0).toLocaleString()} 筆原始資料</summary><ol>{#each sources as source}<li>{source.source_name}<span>{source.source_rows.toLocaleString()} 筆</span></li>{/each}</ol></details>{/if}
 {#if searched}<p class="count" role="status">找到 {chunks.length} 筆相關來源</p>{/if}
 <section aria-label="知識庫查詢結果">
  {#each chunks as chunk (chunk.chunk_id)}
   <article data-testid="knowledge-result"><h2>客語詞彙：<strong>{chunk.headword || '原文資料'}</strong></h2><p>解釋：{chunk.meaning}</p></article>
  {/each}
  {#if searched && !busy && !chunks.length}<p>優先資料中未找到足夠相關內容，請換個詞或描述方式再查。</p>{/if}
 </section>
</main>

<style>
 main {max-width:960px;margin:auto;padding:24px;} header {display:flex;justify-content:space-between;gap:12px;color:var(--muted);flex-wrap:wrap;} a {color:var(--accent);min-height:44px;display:inline-flex;align-items:center;}
 h1 {font-size:clamp(25px,4vw,36px);margin-top:32px;} .intro,.count {color:var(--muted);} form {margin:28px 0;} label {display:block;margin-bottom:8px;} .query {display:flex;gap:12px;} input {flex:1;min-width:0;}
 details {margin:16px 0;} summary {cursor:pointer;min-height:44px;align-content:center;} ol {padding-left:24px;} li {padding:8px 0;} li span {margin-left:20px;color:var(--muted);}
 article {border:1px solid var(--border);border-radius:18px;background:var(--surface);padding:24px;margin:16px 0;} h2 {margin:0;font-size:20px;font-weight:400;} strong {font-weight:800;} article p {white-space:pre-wrap;overflow-wrap:anywhere;}
 @media(max-width:580px){main{padding:16px}.query{flex-direction:column}article{padding:18px}header span{display:block}}
</style>
