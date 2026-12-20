<script lang="ts">
 import type { Citation } from '$lib/evidence';
 let { text, citations = [] }: {text:string;citations?:Citation[]} = $props();
 let active = $state<Citation | null>(null);
 const lines = $derived(text.split('\n').map(line => ({text:line.replace(/^#{1,6}\s+/,''),heading:/^#{1,6}\s+/.test(line)})));
 function parts(value:string) {
  const terms = citations.filter(row => row.source_type === 'knowledge' && (row.display_entry || row.entry));
  const output:{text:string;source?:Citation}[]=[];
  let rest=value;
  while(rest) {
   const matches=terms.map(source => ({source,word:source.display_entry || source.entry,index:rest.indexOf(source.display_entry || source.entry)})).filter(row => row.index>=0).sort((a,b)=>a.index-b.index || b.word.length-a.word.length);
   const match=matches[0];
   if(!match){output.push({text:rest});break;}
   if(match.index)output.push({text:rest.slice(0,match.index)});
   output.push({text:match.word,source:match.source});rest=rest.slice(match.index+match.word.length);
  }
  return output;
 }
</script>
<div class="annotated">{#each lines as line}<div class:heading={line.heading}>{#each parts(line.text) as part}{#if part.source}<button class="term" onclick={() => active = active?.entry_id === part.source?.entry_id ? null : part.source ?? null} aria-expanded={active === part.source}>{part.text}</button>{:else}{part.text}{/if}{/each}{#if !line.text}<br />{/if}</div>{/each}</div>
{#if active}<aside class="annotation" aria-label="詞彙標註" data-testid="word-annotation"><strong>{active.display_entry || active.entry}</strong><p>{active.gloss}</p><p>{active.pinyin.text || '未提供拼音'} · {active.pinyin.verified ? '原載拼音' : '拼音未驗證'}</p><small>{active.dialect === 'hailu' ? '海陸' : '四縣'} · {active.source_level} · {active.source_name}</small><button onclick={() => active=null}>關閉詞卡</button></aside>{/if}
<style>.annotated{white-space:pre-wrap;overflow-wrap:anywhere}.heading{font-size:1.15em;font-weight:800;margin:10px 0}.term{display:inline;min-height:0;padding:0 2px;background:var(--accent-soft);border:0;border-bottom:1px dotted var(--accent);border-radius:3px;font:inherit;font-weight:800;white-space:normal;color:var(--text)}.annotation{border:1px solid var(--border);padding:14px;border-radius:10px;margin-top:10px;font-size:14px;background:var(--surface-2)}p{margin:6px 0}small{display:block;color:var(--muted)}</style>
