import {chromium,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
const out='test-results/speech-live';await mkdir(out,{recursive:true});
const b=await chromium.launch({channel:'msedge',headless:true});
try{
 const p=await b.newPage();
 await p.addInitScript(()=>{window.__speechEvents=[];const AudioBase=window.Audio;window.Audio=class extends AudioBase{constructor(...args){super(...args);for(const type of ['playing','ended','error'])this.addEventListener(type,()=>window.__speechEvents.push(type));}};});
 await p.goto('http://127.0.0.1:5173/?user=live-fallback-proof&session=629466da-e1fb-4729-acbd-165914b8c02f');
 const read=p.getByRole('button',{name:'以客語朗讀此段'}).first();await expect(read).toBeVisible();
 await p.getByLabel('朗讀腔調').first().selectOption('hailu');
 const pending=p.waitForResponse(r=>new URL(r.url()).pathname==='/testui/speech');await read.click();const response=await pending;
 if(response.status()!==200)throw Error('Speech API did not succeed: '+response.status());
 const bytes=await response.body();await writeFile(out+'/fire-hailu.wav',bytes);
 await p.waitForFunction(()=>window.__speechEvents.includes('ended'),{timeout:30000});
 const events=await p.evaluate(()=>window.__speechEvents);
 if(events.includes('error')||!events.includes('playing'))throw Error('Audio playback failed');
 await expect(p.getByRole('alert')).toHaveCount(0);await expect(read).toBeVisible();
 await p.screenshot({path:out+'/playback-success.png',fullPage:true});
 const report={passed:true,text:'火缽添油',dialect:'hailu',speaker:'ov-default-selaie-kiwi',status:200,audio_type:response.headers()['content-type'],bytes:bytes.length,playback_events:events};
 await writeFile(out+'/playback-report.json',JSON.stringify(report,null,2),'utf8');console.log(JSON.stringify(report));
}finally{await b.close();}
