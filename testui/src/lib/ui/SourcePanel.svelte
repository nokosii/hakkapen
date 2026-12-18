<script lang="ts">
 import { sourceCandidates } from '$lib/rag-candidates';
 let { data, name }: { data: unknown; name: string } = $props();
 const sources = $derived(sourceCandidates(name, data));
</script>

{#if sources.length}
 <section class="sources" aria-label="參考資料" data-testid="source-snippets">
  <h3>參考資料</h3>
  {#each sources as source (source.id)}
   <article><p>{source.text.replace(/\*/g, '')}</p><p class="source">來源：{source.source}{source.chunkId ? ` · ${source.chunkId}` : ''}</p></article>
  {/each}
 </section>
{/if}

<style>
 .sources {border:1px solid var(--border);border-radius:16px;padding:16px;margin:12px 0;background:var(--surface);}
 h3 {font-size:18px;margin:0 0 12px;} article+article {border-top:1px solid var(--border);padding-top:12px;margin-top:12px;}
 p {white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0;} .source {color:var(--muted);}
</style>
