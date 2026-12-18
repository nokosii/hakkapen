import {chromium,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
await mkdir('test-results/priority-knowledge',{recursive:true});
const browser=await chromium.launch({channel:'msedge',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];const external=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().startsWith('https://'))external.push(r.url());});
 await page.goto('http://127.0.0.1:5173/knowledge');
 await expect(page.getByTestId('knowledge-result').first().getByRole('heading')).toHaveText('客語詞彙：火缽添油',{timeout:15000});
 await expect(page.getByTestId('knowledge-result')).toHaveCount(2);
 await expect(page.getByRole('radio')).toHaveCount(0);
 await page.getByText('已匯入 1 份優先資料',{exact:false}).click();
 await expect(page.getByRole('listitem')).toHaveCount(1);
 await page.screenshot({path:'test-results/priority-knowledge/desktop.png',fullPage:true});
 const result=await page.request.get('http://127.0.0.1:5173/testui/knowledge?question='+encodeURIComponent('形容火上加油的客語有哪些'));
 await writeFile('test-results/priority-knowledge/query-result.json',JSON.stringify(await result.json(),null,2),'utf8');
 await page.getByLabel('想查什麼？').fill('不存在的測試詞彙QZXV997103');await page.getByRole('button',{name:'查詢知識庫'}).click();
 await expect(page.getByTestId('knowledge-result')).toHaveCount(0);await expect(page.getByRole('status')).toHaveText('找到 0 筆相關來源');
 await page.getByLabel('想查什麼？').fill('形容火上加油的客語有哪些');await page.getByRole('button',{name:'查詢知識庫'}).click();
 await expect(page.getByTestId('knowledge-result')).toHaveCount(2);
 await page.setViewportSize({width:390,height:844});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow');
 await page.screenshot({path:'test-results/priority-knowledge/mobile.png',fullPage:true});
 if(errors.length||external.length)throw Error(JSON.stringify({errors,external}));
 console.log('PASS: real imported sources; fire meaning finds headword first; only idiom dictionary retained; no rating; unknown phrase returns empty; no external requests; desktop/mobile');
}finally{await browser.close();}
