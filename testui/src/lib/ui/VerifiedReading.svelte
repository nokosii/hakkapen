<script lang="ts">
 import SpeechText from './SpeechText.svelte';
 let {text,verifiedText='',language='',dialect='sixian'}:{text:string;verifiedText?:string;language?:string;dialect?:string}=$props();
 let confirmedText=$state('');
 const verified=$derived(language==='hak' && text===verifiedText);
</script>

{#if text.trim()}
 <div class="verified-reading">
  {#if !verified}<label><input type="checkbox" checked={confirmedText===text} onchange={event=>confirmedText=event.currentTarget.checked?text:''} />確認全文為客語，開啟朗讀</label>{/if}
  <SpeechText {text} speak={verified || confirmedText===text} {dialect} showText={false} hideSources={false} />
 </div>
{/if}
<style>.verified-reading{margin-top:12px}label{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--muted);line-height:1.8}input{width:auto}</style>
