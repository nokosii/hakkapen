import { chromium, expect } from '@playwright/test';
import { createServer } from 'node:http';
import { spawn } from 'node:child_process';
import { mkdir, readFile, rm } from 'node:fs/promises';
import { resolve } from 'node:path';
const dir=resolve('test-results/rag-sources');await mkdir(dir,{recursive:true});
const chunks=[{id:'fire-1',content:'火缽添油：比喻火上加油。',document_name:'客語熟語典（測試資料）'}];
const messages=[{id:'question',role:'user',content:'客語熟語典中形容火上加油的客語有哪些？'},{id:'result',role:'assistant',content:[{type:'tool_result',name:'mcp__ragflow__ragflow_retrieval',output:[{type:'text',text:JSON.stringify({data:{chunks}})}]},{type:'text',text:'**火缽添油**，可用來形容「火上加油」。來源：測試詞條。'}]}];
const gateway=createServer((req,res)=>{
 res.setHeader('Content-Type','application/json');
 if(req.url==='/api/v2/auth/tokens'){res.statusCode=201;res.end(JSON.stringify({token:'fixture',expires_at:'2099-01-01T00:00:00Z',user_id:req.headers['x-user-id']}));}
 else if(req.url.includes('/messages'))res.end(JSON.stringify({items:messages,next_cursor:null,has_more:false}));
 else if(req.url.endsWith('/sessions'))res.end(JSON.stringify([{session_id:'review-session',title:'詞義反查測試',created_at:'2026-12-18T00:00:00Z',activity_at:'2026-12-18T00:00:00Z'}]));
 else res.end(JSON.stringify({requests:[],active_run_id:null}));
});
await new Promise(r=>gateway.listen(0,'127.0.0.1',r));
const port=gateway.address().port;
const app=spawn(process.execPath,['node_modules/vite/bin/vite.js','dev','--host','127.0.0.1','--port','5174','--strictPort'],{windowsHide:true,stdio:'pipe',env:{...process.env,HAKKA_TESTUI_LOCAL_CHAT_URL:'',HAKKA_TESTUI_GATEWAY_URL:`http://127.0.0.1:${port}`,HAKKA_TESTUI_API_KEY:'fixture'}});
let browser;let logs='';app.stderr.on('data',d=>logs+=d.toString());
try {
 let ready=false;for(let i=0;i<100;i++){try{const r=await fetch('http://127.0.0.1:5174/');if(r.ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,200));}if(!ready)throw Error(logs);
 browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage({viewport:{width:390,height:844}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:5174/?user=reviewer&session=review-session');
 await expect(page.locator('[data-testid=history-message][data-role=assistant]')).toContainText('火缽添油');
 await expect(page.getByTestId('source-snippets')).toHaveCount(0);
 await expect(page.getByTestId('tool-result')).toHaveCount(0);
 await expect(page.getByTestId('source-snippets').getByRole('radio')).toHaveCount(0);
 await expect(page.getByLabel('回答正確性')).toHaveCount(0);
 await expect(page.getByRole('button',{name:'送出選擇與評分'})).toHaveCount(0);
 const disabled=await page.request.post('http://127.0.0.1:5174/testui/feedback',{data:{rating:5}});
 if(disabled.status()!==410)throw Error('Feedback endpoint still enabled');
 const prose=await page.locator('.bubble .text').allTextContents();if(prose.some(t=>t.includes('*')))throw Error('Asterisk visible');
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow');
 await page.screenshot({path:resolve(dir,'mobile.png'),fullPage:true});
 await page.setViewportSize({width:1440,height:1000});await page.screenshot({path:resolve(dir,'desktop.png'),fullPage:true});
 if(errors.length)throw Error(errors.join('\n'));
 console.log('PASS: source excerpts hidden; direct answer shown, no selection/rating controls, feedback writes disabled, no asterisks, mobile layout');
}finally{await browser?.close();app.kill();await new Promise(r=>gateway.close(r));}
