<script lang="ts">
 import PromptWorkbench from './PromptWorkbench.svelte';
 let { onSuggest }: { onSuggest: (text: string) => void } = $props();
</script>

<section class="conversation-welcome" aria-label="開始查詢客語" data-testid="conversation-welcome">
 <div class="intro"><h2>用自己的生活，寫出客家味</h2><p>從查一個詞、翻一句話，到創作文章與研究整理。</p></div>
 <PromptWorkbench {onSuggest} />
</section>

<style>
 .conversation-welcome {flex:1;min-height:0;overflow-y:auto;padding:28px clamp(16px,3vw,40px) 32px;}.intro {max-width:1100px;margin:0 auto 28px;}h2 {font-family:'Noto Serif TC','PMingLiU',serif;font-size:clamp(26px,3vw,36px);letter-spacing:1px;margin:0 0 8px;font-weight:600;}.intro p {color:var(--muted);margin:0;}
 @media(max-width:580px){.conversation-welcome {padding:20px 16px 28px;}.intro {margin-bottom:22px;}}
</style>
