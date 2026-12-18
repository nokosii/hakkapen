<script lang="ts">
 import PromptWorkbench from './PromptWorkbench.svelte';
 let { onSuggest, userId }: { onSuggest: (text: string) => void; userId: string } = $props();
</script>

<section class="scenario-desk" aria-label="情境寫字桌" data-testid="scenario-desk">
 <div class="intro"><p class="eyebrow">HAKKAGPT / 情境書寫</p><h2>選個用途，<br />把想說的話準備好。</h2><p>從詞彙、生活到創作研究，依你的情境整理提問。</p></div>
 <PromptWorkbench {onSuggest} scope="scenario" {userId} />
</section>

<style>
 .scenario-desk {flex:1;min-height:0;overflow-y:auto;padding:32px clamp(16px,3vw,40px);}.intro {max-width:1100px;margin:0 auto 28px;}.eyebrow {font-size:13px;letter-spacing:2px;color:var(--accent);margin:0 0 14px;}h2 {font-family:'Noto Serif TC','PMingLiU',serif;font-size:clamp(28px,3vw,38px);font-weight:600;line-height:1.5;letter-spacing:1px;margin:0 0 12px;}.intro > p:last-child {color:var(--muted);margin:0;}
 @media(max-width:580px) {.scenario-desk {padding:24px 16px;}.intro {margin-bottom:24px;}}
</style>
