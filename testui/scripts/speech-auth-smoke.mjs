import {chromium,expect} from '@playwright/test';
const b=await chromium.launch({channel:'msedge',headless:true});
try{
 const p=await b.newPage();await p.goto('http://127.0.0.1:5173/?user=live-fallback-proof&session=629466da-e1fb-4729-acbd-165914b8c02f');
 await p.route('**/testui/speech',route=>route.fulfill({status:503,json:{error:'speech_unauthorized'}}));
 const read=p.getByRole('button',{name:'以客語朗讀此段'}).first();await expect(read).toBeVisible();
 const response=p.waitForResponse(r=>new URL(r.url()).pathname==='/testui/speech');await read.click();
 const res=await response;const error=await res.json();
 if(res.status()!==503||error.error!=='speech_unauthorized')throw Error('Unexpected speech response');
 await expect(p.getByRole('alert')).toContainText('客語朗讀服務授權失敗');
 if(p.url().includes('/guard/login'))throw Error('Wrongly treated speech failure as user login failure');
 await p.screenshot({path:'test-results/speech-live/auth-error.png',fullPage:true});console.log('PASS: fixture speech authorization failure is explicit and does not log the user out');
}finally{await b.close();}
