import {chromium, expect} from '@playwright/test';
const b=await chromium.launch({channel:'msedge',headless:true});
const p=await b.newPage({viewport:{width:390,height:844}});
try {
 const messages = [
  {id:'plain',role:'assistant',content:'**這是華語回答**'},
  {id:'zh',role:'assistant',content:'華語片段',units:[{index:0,language:'zh',text:'華語片段'}]},
  {id:'fallback',role:'assistant',content:'翻譯失敗的華語',units:[{index:0,language:'hak',text:'翻譯失敗的華語',label:'此段為華語'}]},
  {id:'hak',role:'assistant',content:'你好附帶華語說明',units:[{index:0,language:'hak',dialect:'hailu',text:'你好'}]},
  {id:'user',role:'user',content:'你好',units:[{index:0,language:'hak',text:'你好'}]}
 ];
 await p.route('**/testui/token',r=>r.fulfill({json:{token:'fixture',expires_at:'2099-01-01T00:00:00Z',user_id:'fixture'}}));
 await p.route('**/api/v2/assistant/**',r=>{
  const path=new URL(r.request().url()).pathname;
  const json=path.endsWith('/sessions') ? [{session_id:'fixture',title:'朗讀顯示測試',created_at:'2026-12-18T00:00:00Z',activity_at:'2026-12-18T00:00:00Z'}] : path.endsWith('/messages') ? {items:messages,next_cursor:null,has_more:false} : {requests:[],active_run_id:null};
  return r.fulfill({json});
 });
 await p.goto('http://127.0.0.1:5173/?user=fixture&session=fixture');
 await expect(p.getByTestId('history-message')).toHaveCount(5);
 await expect(p.getByRole('button',{name:'以客語朗讀此段'})).toHaveCount(1);
 for(const id of ['這是華語回答','華語片段','翻譯失敗的華語','附帶華語說明']) {
  await expect(p.getByText(id,{exact:true})).toBeVisible();
 }
 const read=p.getByRole('button',{name:'以客語朗讀此段'}).first(); await expect(read).toBeVisible({timeout:60000});
 const prose=await p.locator('.bubble .text').allTextContents(); if(prose.some(s=>s.includes('*')))throw Error('Asterisk visible');
 // A known PCM fixture verifies browser playback independently of the expired live credential.
 const wav=Buffer.alloc(44+16000*2*3); wav.write('RIFF');wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(16000,24);wav.writeUInt32LE(32000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(wav.length-44,40);
 let payload;
 await p.route('**/testui/speech',async route=>{payload=route.request().postDataJSON();await route.fulfill({status:200,contentType:'audio/wav',body:wav});});
 await read.click();await expect(p.getByRole('button',{name:'停止朗讀'})).toBeVisible();
 if(payload.dialect!=='hailu'||!payload.text)throw Error('Incorrect speech payload');
 await p.getByRole('button',{name:'停止朗讀'}).click();await expect(read).toBeVisible();
 await p.unroute('**/testui/speech'); await p.route('**/testui/speech',r=>r.fulfill({status:502,json:{error:'speech_unavailable'}}));
 await read.click();await expect(p.getByRole('alert')).toContainText('客語朗讀暫時無法使用');
 if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Overflow');
 await p.screenshot({path:'test-results/redesign/reading-mobile.png',fullPage:true});
 await p.reload();await expect(p.getByRole('button',{name:'以客語朗讀此段'}).first()).toBeVisible({timeout:30000});
 console.log('PASS: only marked Hakka has controls; Mandarin, fallback, unlabelled text and user text have none; no asterisks, reading request, playback/stop fixture, failure feedback, mobile layout and reloaded controls');
} finally {await b.close();}
