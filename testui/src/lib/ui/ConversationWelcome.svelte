<script lang="ts">
 import Icon from './Icon.svelte';
 let { onSuggest }: { onSuggest: (text: string) => void } = $props();
 const cards = [
  { icon: 'search', title: '想找怎樣的客語說法？', detail: '寫下想表達的意思，或貼上想了解的客語詞彙。', example: '形容火上加油的客語有哪些', prompt: '形容火上加油的客語有哪些' },
  { icon: 'user', title: '把想說的話，說出來', detail: '華語轉客語，拉近彼此距離', example: '我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了', prompt: '請幫我把「我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了」翻成客語。' },
  { icon: 'info', title: '走進客家生活', detail: '探索飲食、節慶與文化故事', example: '請介紹客庄「擐雞酒」的習俗', prompt: '請介紹客庄「擐雞酒」的習俗' },
  { icon: 'globe', title: '從客家出發，理解世界', detail: '探索客家歷史、文化、教育、產業與當代議題，從客家觀點提問與思考。', example: '人口外移如何影響客庄生活、地方產業與客語傳承？', prompt: '人口外移如何影響客庄生活、地方產業與客語傳承？請從客家觀點分析。' }
 ];
</script>

<section class="conversation-welcome" aria-label="開始查詢客語" data-testid="conversation-welcome">
 <div class="intro"><h2>用自己的生活，寫出客家味</h2><p>從查一個詞、翻一句話，到走進客家生活。</p></div>
 <div class="cards">{#each cards as card}<button onclick={() => onSuggest(card.prompt)} data-testid="conversation-card"><span class="icon"><Icon name={card.icon} size={24} /></span><strong>{card.title}</strong><span class="detail">{card.detail}</span><span class="example">試試：{card.example}</span><span class="arrow" aria-hidden="true">↗</span></button>{/each}</div>
 <p class="hint">選個範例帶入對話框，確認後再送出。</p>
</section>

<style>
 .conversation-welcome {flex:1;min-height:0;overflow-y:auto;padding:28px clamp(16px,3vw,40px) 32px;}.intro {max-width:1100px;margin:0 auto 28px;}h2 {font-family:'Noto Serif TC','PMingLiU',serif;font-size:clamp(26px,3vw,36px);letter-spacing:1px;margin:0 0 8px;font-weight:600;}.intro p {color:var(--muted);margin:0;}
 .cards {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;max-width:1100px;margin:0 auto;}.cards button {position:relative;flex-direction:column;align-items:flex-start;justify-content:flex-start;text-align:left;white-space:normal;border-radius:18px;padding:24px;gap:10px;}.cards button:hover {background:var(--accent-soft);}.icon {color:var(--accent);}.cards strong {font-size:19px;font-weight:650;padding-right:20px;}.detail {font-size:14px;color:var(--muted);}.example {font-size:14px;color:var(--accent);margin-top:4px;}.arrow {position:absolute;right:22px;top:22px;color:var(--muted);}.hint {max-width:1100px;margin:20px auto 0;color:var(--muted);font-size:13px;}
 @media(max-width:580px){.conversation-welcome {padding:20px 16px 28px;}.intro {margin-bottom:22px;}.cards {grid-template-columns:1fr;gap:12px;}.cards button {padding:18px;gap:8px;}.cards strong {font-size:18px;}}
</style>
