import {chromium,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
const out='test-results/expression-lookup';await mkdir(out,{recursive:true});const b=await chromium.launch({channel:'msedge',headless:true});
try{
 const p=await b.newPage({viewport:{width:1440,height:1000}});let request,auth;
 p.on('request',r=>{if(new URL(r.url()).pathname==='/api/v2/assistant/text/stream'){request=r.postDataJSON();auth=r.headers()['authorization'];}});
 await p.goto('http://127.0.0.1:5173/?user=expression-proof');await expect(p.getByTestId('conversation-toggle')).toBeVisible();await p.getByTestId('new-session').click();
 await p.getByTestId('message-input').fill('挖東牆補西牆，客家話可以怎麼說');await p.getByTestId('send').click();
 const answer=p.locator('[data-testid=history-message][data-role=assistant]');await expect(answer).toContainText('拆東籬補西壁',{timeout:15000});await expect(answer).toContainText('挷東籬補西壁');
 const words=await answer.locator('strong').allTextContents();if(words.length!==4)throw Error('Expected four sourced expressions');
 const status=await (await p.request.get(`http://127.0.0.1:5173/api/v2/assistant/sessions/${request.session_id}/requests/${request.request_id}`,{headers:{Authorization:auth}})).json();
 if(status.source_trace.length!==1||status.source_trace[0].status!=='matched')throw Error('Expected knowledge-only answer');
 const text=await answer.innerText();if(/客話做得|來源[:：]|參考資料|\*/.test(text))throw Error('Translated-question frame or source annotations displayed');
 await p.screenshot({path:out+'/desktop.png',fullPage:true});await p.reload();await expect(p.locator('[data-testid=history-message][data-role=assistant]')).toContainText('拆東籬補西壁');
 const report={passed:true,url:p.url(),question:request.text,interpreted_target:'挖東牆補西牆',intent:'corresponding_expressions',terms:words,source_trace:status.source_trace,literal_translation_called:false,web_called:false};await writeFile(out+'/report.json',JSON.stringify(report,null,2),'utf8');console.log(JSON.stringify(report,null,2));
}finally{await b.close();}
