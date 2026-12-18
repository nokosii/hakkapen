import {chromium,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
const output='test-results/hakkagpt-fallbacks';await mkdir(output,{recursive:true});
const browser=await chromium.launch({channel:'msedge',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});let submission,auth;const errors=[];const reports=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(new URL(r.url()).pathname==='/api/v2/assistant/text/stream'){submission=r.postDataJSON();auth=r.headers()['authorization'];}});
 await page.goto('http://127.0.0.1:5173/?user=live-fallback-proof');await expect(page.getByTestId('conversation-toggle')).toBeVisible();
 const cases=[
  {name:'knowledge',question:'形容火上加油的客語有哪些',contains:'火缽添油',stages:['mcp__ragflow__ragflow_retrieval']},
  {name:'translation',question:'請把「這艘太空船明天將飛往木星的研究基地」翻成客語。',contains:'木星',stages:['mcp__ragflow__ragflow_retrieval','hakka_translate']},
  {name:'web',question:'請介紹詹姆斯韋伯太空望遠鏡的主要觀測用途',contains:'望遠鏡',stages:['mcp__ragflow__ragflow_retrieval','hakka_translate','search_web']}
 ];
 for(const test of cases){
  await page.getByTestId('new-session').click();await page.getByTestId('message-input').fill(test.question);await page.getByTestId('send').click();
  const assistant=page.locator('[data-testid=history-message][data-role=assistant]');
  await expect(assistant).toContainText(test.contains,{timeout:180000});
  await expect(page.getByTestId('error')).toHaveCount(0);
  const status=await (await page.request.get(`http://127.0.0.1:5173/api/v2/assistant/sessions/${submission.session_id}/requests/${submission.request_id}`,{headers:{Authorization:auth}})).json();
  const actual=status.source_trace.map(s=>s.stage);if(JSON.stringify(actual)!==JSON.stringify(test.stages))throw Error('Stage mismatch '+JSON.stringify(status));
  if(test.name!=='knowledge'){
   if(status.source_trace[0].status!=='no_match')throw Error('Fixture unexpectedly matched local knowledge');
   const translation=status.source_trace[1];
   if(!translation.evidence?.remote_tools.includes('hakka_translate'))throw Error('Translation did not actually call HakkaGPT translate');
   if(test.name==='web'&&!status.source_trace[2].evidence?.remote_tools.includes('search_web'))throw Error('Web did not actually call remote search');
  }
  const text=await assistant.innerText();if(/參考資料|來源[:：]|出處[:：]|https?:\/\/|\*/.test(text))throw Error('Source annotations visible: '+text);
  await expect(page.getByTestId('source-snippets')).toHaveCount(0);await expect(page.getByTestId('tool-result')).toHaveCount(0);
  await page.screenshot({path:output+'/'+test.name+'.png',fullPage:true});
  const report={case:test.name,question:test.question,url:page.url(),status:status.status,source_trace:status.source_trace,answer:text,source_ui_hidden:true};reports.push(report);
  await writeFile(output+'/report.json',JSON.stringify({passed:true,results:reports},null,2),'utf8');
  console.log(JSON.stringify({case:test.name,stages:actual,remote_tools:status.source_trace.flatMap(s=>s.evidence?.remote_tools||[]),status:status.status}));
 }
 await page.reload();await expect(page.locator('[data-testid=history-message][data-role=assistant]')).toContainText('望遠鏡',{timeout:15000});
 await expect(page.getByTestId('source-snippets')).toHaveCount(0);
 await page.setViewportSize({width:390,height:844});if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow');
 await page.screenshot({path:output+'/mobile.png',fullPage:true});
 if(errors.length)throw Error(errors.join('\n'));
 console.log('PASS: live HakkaGPT API fallback, audited order, source-free answers, reloaded history and mobile layout');
}finally{await browser.close();}
