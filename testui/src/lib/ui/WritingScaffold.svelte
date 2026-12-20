<script lang="ts">
 import { getContext } from 'svelte';
 import { NO_INTERACTIONS, type Interactions } from '$lib/interactions';
 const interactions=getContext<Interactions>('hakka-interactions') ?? NO_INTERACTIONS;
 let {role,userId,onInsert,onSuggest}:{role:string;userId:string;onInsert:(text:string)=>void;onSuggest:(text:string)=>void}=$props();
 const templates:Record<string,{label:string;text:string}[]>={
  student:[{label:'先觀察，再寫感受',text:'今天在＿＿，我看見＿＿。\n最難忘的是＿＿。\n我想＿＿。'},{label:'保留一句原話',text:'人物：＿＿\n發生的事情：＿＿\n一句聽過的原話：＿＿\n我的感受：＿＿'}],
  teacher:[{label:'情境教學設計',text:'學習目標：＿＿\n生活情境：＿＿\n對照的客語說法與來源：＿＿\n比較用法的問題：＿＿\n學生練習：＿＿'}],
  writer:[{label:'人物與場景',text:'時空與地點：＿＿\n人物的動作：＿＿\n人物原話：＿＿\n想留下的意象：＿＿\n仍待查證的客庄細節：＿＿'}],
  researcher:[{label:'語料札記',text:'研究問題：＿＿\n腔調／地區／時期：＿＿\n原句與出處：＿＿\n詞義與情境：＿＿\n不同版本：＿＿\n待查事項：＿＿'}]
 };
 let value=$state('');let loaded=$state('');let words=$state<{word:string;meaning:string;reviewed?:boolean}[]>([]);
 $effect(()=>{const key=`hakkagpt-vocabulary-v1:${userId}`;try{words=JSON.parse(localStorage.getItem(key) || '[]');}catch{words=[];}loaded=key;});
 $effect(()=>{if(loaded)try{localStorage.setItem(loaded,JSON.stringify(words));}catch{}});
 const options=$derived(templates[role] || templates.student);
 function fill(index:number){value=options[index]?.text || '';interactions.event('scaffold_used',{role,mode:options[index]?.label});}
</script>
<details class="scaffold"><summary>書寫鷹架與詞彙複習</summary><p>先用華語結構整理自己的材料，再查客語說法，逐步改寫。這裡提供寫作提示，不將未覆核句型當成客語原典。</p><div class="actions">{#each options as option,index}<button onclick={()=>fill(index)}>{option.label}</button>{/each}</div><textarea aria-label="書寫句型填空" bind:value={value} placeholder="選擇一個寫作起點，再把空格換成自己的材料。" rows="5"></textarea><button disabled={!value.trim()} onclick={()=>{onInsert(value);interactions.event('draft_inserted',{mode:'scaffold',role,chars:value.length});}}>加到草稿末尾</button><p>寫到拿不準的意思，可回到找詞區準備查詢；候選說法能帶入草稿。</p>{#if role==='student'}<h4>我選過的客語詞彙</h4><p>選用候選時保存在此瀏覽器，可自行標記複習。</p>{#each words as word}<article><strong>{word.word}</strong><p>{word.meaning}</p><button onclick={()=>{word.reviewed=!word.reviewed;words=[...words];}}>{word.reviewed?'已複習':'標記已複習'}</button><button onclick={()=>onSuggest(word.word+'是甚麼意思？請說明用法並附來源。')}>再查用法</button></article>{:else}<p>在查詢結果選用客語說法後，這裡會保留詞彙。</p>{/each}<button disabled={!words.length} onclick={()=>words=[]}>清除複習紀錄</button>{/if}</details>
<style>.scaffold{border:1px solid var(--border);border-radius:14px;padding:18px;margin-bottom:20px}summary{cursor:pointer;font-weight:800}p{color:var(--muted);font-size:14px;line-height:1.9}.actions{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}textarea{width:100%;line-height:2;margin-bottom:12px}article{border-top:1px solid var(--border);padding:12px 0}article button{margin-right:8px}</style>
