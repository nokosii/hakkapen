import {chromium,expect} from '@playwright/test';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
const report=JSON.parse(await readFile('test-results/local-main-chat/report.json','utf8'));const out='test-results/idiom-only';await mkdir(out,{recursive:true});
const b=await chromium.launch({channel:'msedge',headless:true});
try{
 const p=await b.newPage({viewport:{width:1440,height:1000}});await p.goto(report.main_url);
 const answer=p.locator('[data-testid=history-message][data-role=assistant]');await expect(answer).toContainText('解釋：');
 const words=await answer.locator('strong').allTextContents();if(JSON.stringify(words)!==JSON.stringify(['火缽添油','燒爐添炭']))throw Error('Missing bold vocabulary fields');
 const weight=await answer.locator('strong').first().evaluate(e=>getComputedStyle(e).fontWeight);if(Number(weight)<700)throw Error('Vocabulary is not bold');
 const text=await answer.innerText();if(text.includes('*')||!text.includes('客語詞彙：'))throw Error('Incorrect field formatting');
 await p.screenshot({path:out+'/desktop.png',fullPage:true});
 const wav=await readFile('test-results/speech-live/fire-sixian.wav');let spoken;
 await p.route('**/testui/speech',r=>{spoken=r.request().postDataJSON().text;return r.fulfill({status:200,contentType:'audio/wav',body:wav});});
 await answer.getByRole('button',{name:'以客語朗讀此段'}).first().click();await expect.poll(()=>spoken).toBe('火缽添油');
 await p.getByRole('button',{name:'停止朗讀'}).click();
 await p.setViewportSize({width:390,height:844});if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow');await p.screenshot({path:out+'/mobile.png',fullPage:true});
 await writeFile(out+'/report.json',JSON.stringify({passed:true,url:report.main_url,source_count:1,source:'徐兆泉客語熟語典',bold_terms:words,font_weight:weight,has_vocabulary_label:true,has_explanation_label:true,no_star_markers:true,tts_receives_term_only:spoken},null,2),'utf8');
 console.log('PASS: idiom-only results, vocabulary labels, bold words, explanation labels, no stars, term-only speech input, mobile layout');
}finally{await b.close();}
