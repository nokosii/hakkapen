<script lang="ts">
 import {getContext} from 'svelte';
 import {NO_INTERACTIONS,type Interactions} from '$lib/interactions';
 import AnnotatedText from './AnnotatedText.svelte';
 import type {Citation} from '$lib/evidence';
 let {text,citations=[],onChange}:{text:string;citations?:Citation[];onChange:(text:string)=>void}=$props();
 const interactions=getContext<Interactions>('hakka-interactions')??NO_INTERACTIONS;
 const sentences=$derived(text.split(/(?<=[。！？\n])/).filter(Boolean));
 let rejected=$state<number[]>([]);
 function decide(index:number,remove:boolean){rejected=remove?[...new Set([...rejected,index])]:rejected.filter(row=>row!==index);onChange(sentences.filter((_,i)=>!rejected.includes(i)).join(''));interactions.event(remove?'sentence_rejected':'sentence_accepted',{scope:'generate',sentence_id:String(index)});}
</script>
<details><summary>逐句檢視與詞彙點查</summary><p>點選有標記的詞查看詞義與拼音。略過的句子不會帶入文稿；下方預覽仍可自行修改。</p>{#each sentences as sentence,index}<article class:rejected={rejected.includes(index)}><AnnotatedText text={sentence} {citations} /><div><button onclick={()=>decide(index,false)} aria-pressed={!rejected.includes(index)}>採用這句</button><button onclick={()=>decide(index,true)} aria-pressed={rejected.includes(index)}>略過這句</button></div></article>{/each}</details>
<style>details{margin-top:20px}summary{cursor:pointer;font-weight:800}article{border:1px solid var(--border);padding:14px;border-radius:10px;margin:10px 0;line-height:2}article>div{display:flex;gap:10px;flex-wrap:wrap;margin-top:8px}.rejected{opacity:.6}p{font-size:13px;color:var(--muted)}</style>
