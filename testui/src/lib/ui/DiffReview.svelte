<script lang="ts">
 import { getContext } from 'svelte';
 import type { Diff } from '$lib/evidence';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 let { diff, onChange }: { diff: Diff; onChange: (value:string)=>void } = $props();
 const interactions = getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 let rejected = $state<string[]>([]);
 function decide(id:string, reject:boolean) {
  rejected = reject ? [...new Set([...rejected,id])] : rejected.filter(item => item !== id);
  interactions.event(reject ? 'sentence_rejected':'sentence_accepted',{sentence_id:id,scope:'polish'});
  onChange(diff.sentences.map(row => rejected.includes(row.id) ? row.before : row.after).join(''));
 }
</script>
<section class="diff" aria-label="逐句修改與理由" data-testid="polish-diff">
 <p class="summary" role="status">{diff.message}（相似度 {(diff.similarity*100).toFixed(1)}%）</p>
 {#each diff.sentences.filter(row => row.changed) as row (row.id)}<article><div class="sentence">{#each row.operations as operation}{#if operation.type === 'delete'}<del>{operation.text}</del>{:else if operation.type === 'insert'}<ins>{operation.text}</ins>{:else}{operation.text}{/if}{/each}</div><ul>{#each row.reasons as reason}<li>{reason}</li>{/each}</ul><div><button class:chosen={!rejected.includes(row.id)} onclick={() => decide(row.id,false)}>接受這句</button><button class:chosen={rejected.includes(row.id)} onclick={() => decide(row.id,true)}>保留原句</button></div></article>{/each}
</section>
<style>.diff{margin-top:16px}.summary{font-size:14px;color:var(--muted)}article{padding:14px;border:1px solid var(--border);border-radius:10px;margin:10px 0}.sentence{white-space:pre-wrap;line-height:2;overflow-wrap:anywhere}del{color:var(--danger);text-decoration:line-through;background:var(--danger-soft)}ins{color:var(--accent);background:var(--accent-soft);text-decoration:none;border-bottom:2px solid var(--accent)}ul{font-size:13px;color:var(--muted);padding-left:22px}article>div:last-child{display:flex;gap:8px;flex-wrap:wrap}.chosen{border-color:var(--accent);background:var(--accent-soft)}</style>
