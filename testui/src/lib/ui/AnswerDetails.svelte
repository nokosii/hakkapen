<script lang="ts">
 import { getContext } from 'svelte';
 import type { Evidence, Candidate } from '$lib/evidence';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 let { data, text = '', messageId = '' }: { data: Evidence; text?: string; messageId?: string } = $props();
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 const add = getContext<((word:string)=>void) | undefined>('add-to-writing-draft');
 const remember = getContext<((word:string,meaning:string)=>void) | undefined>('remember-vocabulary');
 let order = $state('source'); let selected = $state(''); let rejected = $state<string[]>([]); let table = $state(false);
 let reportOpen = $state(false); let category = $state('vocabulary'); let description = $state(''); let reportStatus = $state(''); let sending = $state(false);
 const citations = $derived((data.citations ?? []).filter(c => c.binding === 'excerpt' || c.source_type !== 'knowledge' || !text || text.includes(c.display_entry || c.entry)));
 const candidates = $derived.by(() => {
  const rows = (data.candidates ?? []).filter(c => c.source_type === 'machine_translation' || !text || text.includes(c.word)).slice();
  if (order === 'source') rows.sort((a,b) => a.source_level.localeCompare(b.source_level));
  if (order === 'context') rows.sort((a,b) => (b.relevance_score ?? 0) - (a.relevance_score ?? 0));
  if (order === 'dialect') rows.sort((a,b) => Number(b.pinyin.verified) - Number(a.pinyin.verified));
  if (order === 'probability') rows.sort((a,b) => (b.probability ?? -1) - (a.probability ?? -1));
  return rows;
 });
 const machine = $derived(candidates.length > 0 && candidates.every(row => row.source_type === 'machine_translation'));
 const dialectNames:Record<string,string>={sixian:'四縣',hailu:'海陸',nansixian:'南四縣',dapu:'大埔',raoping:'饒平',zhaoan:'詔安'};
 const dialectName = (code:string) => dialectNames[code] || '腔調未標示';
 const status = $derived(citations.some(c => c.source_type === 'knowledge') ? 'hit' : data.grounding_status === 'hit' ? 'partial' : data.grounding_status);
 let shown = '';
 $effect(() => {
  const stamp = messageId+':'+candidates.map(row=>row.id).sort().join(',');
  if (messageId && candidates.length && shown !== stamp) { shown=stamp; interactions.event('candidate_shown',{source_id:messageId,change_count:candidates.length}); }
 });
 function choose(row: Candidate) { selected = row.id; rejected = rejected.filter(id => id !== row.id); if (row.language !== 'zh') remember?.(row.word,row.meaning); interactions.event('candidate_selected',{candidate_id:row.id,word:row.word,dialect:row.dialect}); }
 function reject(row: Candidate) { if (!rejected.includes(row.id)) rejected = [...rejected,row.id]; if(selected === row.id) selected=''; interactions.event('candidate_rejected',{candidate_id:row.id,word:row.word}); }
 async function report() {
  if (!description.trim() || sending) return; sending = true; reportStatus = '';
  try {
   const response = await fetch('/testui/sovereignty/report',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({category,description,source_id:citations[0]?.entry_id || messageId})});
   const value = await response.json(); if(!response.ok) throw new Error(); reportStatus=`已送交覆核，回報編號：${value.id}`; description='';
  } catch { reportStatus='回報未完成，請稍後重試。'; } finally { sending=false; }
 }
</script>

<section class="evidence" aria-label="回答依據與候選" data-testid="answer-evidence">
 {#if data.translation_notice}<p class="grounding" role="status">{data.translation_notice}</p>{/if}
 {#if status && status !== 'hit'}<p class="grounding" role="status" data-testid="grounding-warning">{status === 'no_hit' ? '知識庫未命中，以下為模型生成，請自行查證' : '知識庫資料僅部分相關，生成內容仍須查證。'}{#if citations.some(c => c.source_type === 'web')} 已附實際搜尋取得的網路來源。{/if}</p>{/if}
 {#if data.pinyin?.requested || data.pinyin?.text}<details class="pinyin" open={!!data.pinyin?.requested}><summary>拼音對照 · {data.pinyin?.dialect === 'hailu' ? '海陸' : '四縣'}</summary><p>{data.pinyin?.text || '目前沒有可核對的拼音，未推測讀音。'}</p><small>{data.pinyin?.system} · {data.pinyin?.verified ? '與原載資料一致' : '拼音未驗證'}</small></details>{/if}
 {#if candidates.length}
  <div class="candidate-heading"><h4>{machine ? '選擇適合的譯文' : '選擇適合你的說法'}</h4><label>排序依據<select aria-label="候選排序依據" bind:value={order}><option value="source">{machine ? '模型原始次序' : '來源等級'}</option>{#if machine}<option value="probability">模型相對機率</option>{:else}<option value="context">情境與檢索吻合</option><option value="dialect">腔調拼音完整度</option>{/if}</select></label></div>
  <p class="note">{machine ? '機器翻譯、未經覆核；相對機率僅比較本次候選，不是正確率。相近說法合併後可能少於三個。' : order === 'source' ? '依來源等級排列；同級保留原典次序。' : order === 'context' ? '依實際文字檢索相關程度排列，不代表專家評分。' : '優先呈現本腔調有原載拼音的說法。'}{#if !machine}條件相同時順序可能相同。不同來源並列，供你決定。{/if}</p>
  <div class="candidates">{#each candidates as row (row.id)}<article class:selected={selected === row.id} class:rejected={rejected.includes(row.id)} data-testid="candidate-card"><header><strong>{row.word}</strong><span class="level">{row.source_type === 'machine_translation' ? '機器翻譯 · 未經覆核' : row.source_level}</span></header><p>{row.source_type === 'machine_translation' ? '原文：' : ''}{row.meaning}</p>{#if row.source_type === 'machine_translation' && row.probability != null}<p class="note">模型相對機率 {(row.probability*100).toFixed(1)}%（不是正確率）</p>{/if}<small>{row.pinyin.text || '尚無本腔調拼音'} · {row.pinyin.verified ? '原典拼音' : '拼音未驗證'} · {row.dialect === 'hailu' ? '海陸' : '四縣'}</small><details><summary>情境差異與排序說明</summary><p class="context">{row.difference}</p><small>{row.region} · {row.rank_reason}</small></details><div class="actions"><button class:chosen={selected === row.id} onclick={() => choose(row)}>{selected === row.id ? '已選用' : '選用此說法'}</button><button class="ghost" onclick={() => reject(row)}>{rejected.includes(row.id) ? '已略過' : '略過'}</button>{#if add}<button class="ghost" onclick={() => { choose(row); add?.(row.word); }}>帶入草稿</button>{/if}</div></article>{/each}</div>
  {#if !machine}<button class="ghost" onclick={() => table = !table} aria-expanded={table}>漢字—拼音—華語三欄對照</button>{/if}
  {#if table && !machine}<div class="table-wrap"><table><thead><tr><th>客語漢字</th><th>拼音</th><th>華語解釋</th></tr></thead><tbody>{#each candidates as row}<tr><td>{row.word}</td><td>{row.pinyin.text || '未提供'}<small>{!row.pinyin.verified ? '（未驗證）' : ''}</small></td><td>{row.meaning}</td></tr>{/each}</tbody></table></div>{/if}
 {/if}
 {#if citations.length}<details><summary>來源卡片 · {citations.length} 筆</summary><div class="sources">{#each citations as source}<article data-testid="citation-card"><header><span class="level">{source.source_level}</span><strong>{source.entry}</strong></header>{#if source.display_entry && source.display_entry !== source.entry}<p class="note">文中用字：{source.display_entry}；此卡保留原典詞目。</p>{/if}<p>{source.source_name}{source.source_row ? ` · 第 ${source.source_row} 列` : ''} · 版本 {source.version ?? 1}</p><p>{source.gloss}</p><small>{source.region} · {dialectName(source.dialect)}<br />{source.license_status} · {source.review_status}{#if source.attribution}<br />署名：{source.attribution}{/if}</small><details><summary>筆目定位</summary><small>筆目：{source.entry_id || source.source_id}{#if source.collection_id}<br />Collection：{source.collection_name} · {source.collection_id}<br />文件：{source.document_id}<br />Chunk：{source.source_id}{/if}</small></details>{#if source.url?.startsWith('https://')}<a href={source.url} target="_blank" rel="noreferrer">開啟原始來源</a>{/if}</article>{/each}</div></details>{/if}
 {#if data.alignment?.length}<details><summary>全文漢字—拼音—華語對照</summary><div class="table-wrap"><table><thead><tr><th>客語</th><th>拼音</th><th>華語創作底稿</th></tr></thead><tbody>{#each data.alignment as row}<tr><td>{row.han}</td><td>{row.pinyin || '未提供'}<small>{!row.verified ? '（未驗證）' : ''}</small></td><td>{row.zh}</td></tr>{/each}</tbody></table></div></details>{/if}
 <button class="ghost" onclick={() => reportOpen = !reportOpen} aria-expanded={reportOpen}>回報錯誤</button>
 {#if reportOpen}<form onsubmit={event => { event.preventDefault(); void report(); }}><label>問題類型<select bind:value={category}><option value="vocabulary">詞彙</option><option value="pinyin">拼音</option><option value="culture">文化敘述</option><option value="other">其他</option></select></label><label>需要更正的內容<textarea bind:value={description} maxlength={4000} rows="3" placeholder="請描述問題；可補充資料出處，請勿填入非必要個資。"></textarea></label><button disabled={sending || !description.trim()}>送交覆核</button><a href="/research">查看我的回報進度</a></form>{/if}
 {#if reportStatus}<p role="status">{reportStatus}</p>{/if}
</section>

<style>
 .evidence{margin-top:16px;border-top:1px solid var(--border);padding-top:12px;font-size:14px;line-height:1.8}.grounding{padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-2)}h4,p{margin:4px 0 10px}.candidate-heading,header,.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.candidate-heading{justify-content:space-between}.candidates,.sources{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}article{border:1px solid var(--border);padding:14px;border-radius:12px;min-width:0;overflow-wrap:anywhere}.selected{border-color:var(--accent);background:var(--accent-soft)}.rejected{opacity:.65}.level{display:inline-block;border:1px solid var(--border);border-radius:5px;padding:0 6px;font-size:12px}.note,small,.context{color:var(--muted);font-size:12px}small{display:block}select,textarea{max-width:100%;background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:7px}.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:380px}td,th{border:1px solid var(--border);padding:8px;text-align:left;vertical-align:top}.pinyin p{white-space:pre-wrap}summary{cursor:pointer;padding:8px 0}form label{display:block;margin-top:8px}textarea{width:100%}.actions button{font-size:13px}a{color:var(--accent);margin:6px;display:inline-block}@media(max-width:650px){.candidates,.sources{grid-template-columns:1fr}.candidate-heading{align-items:flex-start;flex-direction:column}}
</style>
