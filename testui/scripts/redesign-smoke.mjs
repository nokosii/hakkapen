import { chromium, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
const user = 'codex-ui-smoke-' + Date.now();
const browser = await chromium.launch({headless:true,channel:"msedge"});
const page = await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[];
page.on('pageerror', e=>errors.push(e.message));
await mkdir('test-results/redesign',{recursive:true});
try {
 await page.goto('http://127.0.0.1:5173/?user='+user);
 await page.getByRole('heading',{name:'每一句，都是親近的開始。'}).waitFor();
 await page.screenshot({path:'test-results/redesign/desktop.png',fullPage:true});
 await page.getByRole('button',{name:/一句一句，學客語/}).click();
 await page.getByTestId('message-input').waitFor();
 await page.waitForFunction(()=>document.querySelector('[data-testid=message-input]')?.value.includes('問候')); 
 await page.getByTestId('message-input').fill('請用華語簡短回答：你好。');
 await page.getByTestId('send').click();
 await expect(page.getByTestId('live-reply').or(page.locator('[data-testid=history-message][data-role=assistant]')).first()).toContainText('你好', {timeout:60000});
 if(await page.getByTestId('error').count()) throw Error(await page.getByTestId('error').innerText());
 await expect(page.getByTestId('stop')).toHaveCount(0,{timeout:60000});
 await page.reload();
 await expect(page.locator('[data-testid=history-message][data-role=assistant]').first()).toContainText('你好',{timeout:30000});
 await page.screenshot({path:'test-results/redesign/chat.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:'test-results/redesign/mobile.png',fullPage:true});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)) throw Error('Horizontal overflow');
 await page.getByTestId('open-drawer').click();
 await page.getByText('使用者設定',{exact:true}).click();
 await page.getByTestId('user-input').waitFor({state:'visible'});
 await page.screenshot({path:'test-results/redesign/mobile-drawer.png',fullPage:true});
 await page.emulateMedia({colorScheme:'dark'});
 await page.screenshot({path:'test-results/redesign/mobile-dark.png',fullPage:true});
 console.log(JSON.stringify({errors,body:(await page.locator('main').innerText()).slice(0,1200)}));
 if(errors.length) throw Error('Browser runtime errors');
} finally {await browser.close();}

