import {test,expect} from '@playwright/test';

test('real reverse lookup displays two bound sources, candidates, annotations and persisted metadata',async({page})=>{
 await page.goto('/?user=sovereignty-'+crypto.randomUUID());
 await page.getByTestId('message-input').fill('形容火上加油的客語有哪些');
 await page.getByTestId('send').click();
 const evidence=page.getByTestId('answer-evidence').last();
 await expect(evidence.getByTestId('candidate-card')).toHaveCount(2);
 await expect(evidence.getByTestId('citation-card')).toHaveCount(0);
 await expect(evidence.getByTestId('answer-source')).toHaveText('來源：RAG 知識庫');
 await expect(evidence).toContainText('火缽添油');await expect(evidence).toContainText('燒爐添炭');
 await evidence.getByTestId('candidate-card').first().getByRole('button',{name:'選用此說法',exact:true}).click();
 await expect(evidence.getByRole('button',{name:'已選用',exact:true})).toBeVisible();
 await evidence.getByTestId('candidate-card').last().getByRole('button',{name:'略過',exact:true}).click();
 await evidence.getByLabel('候選排序依據').selectOption('context');
 await evidence.getByRole('button',{name:'漢字—拼音—華語三欄對照'}).click();
 await expect(evidence.getByRole('columnheader',{name:'客語漢字'})).toBeVisible();
 await page.getByTestId('history-message').filter({has:evidence}).getByRole('button',{name:'火缽添油',exact:true}).first().click();
 await expect(page.getByTestId('word-annotation')).toContainText('來源：RAG 知識庫');
 await evidence.getByRole('button',{name:'回報錯誤',exact:true}).click();
 await evidence.getByLabel('需要更正的內容').fill('本機驗收：請核對原載拼音體系。');
 await evidence.getByRole('button',{name:'送交覆核'}).click();await expect(evidence).toContainText('已送交覆核');
 await page.reload();await expect(page.getByTestId('citation-card')).toHaveCount(0);
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});

test('draft preview, source-free warning, sentence rejection, diff and undo preserve author control',async({page})=>{
 await page.route('**/testui/writing/generate',route=>route.fulfill({json:{text:'客庄故事。𠊎聽阿婆講古。',terms:[],dialect:'sixian',warnings:[],grounding_status:'no_hit',citations:[],candidates:[],pinyin:{system:'測試回應',dialect:'sixian',text:'',verified:false},alignment:[{id:'0',han:'客庄故事。',zh:'客庄故事。',pinyin:'',verified:false}]}}));
 await page.route('**/testui/writing',route=>route.fulfill({json:{text:'客庄故事。',terms:[],knowledge_matched:false,grounding_status:'no_hit',pinyin:{system:'未取得',dialect:'sixian',text:'',verified:false},diff:{similarity:.8,substantive_change:true,message:'請檢視修改',sentences:[{id:'0',before:'客莊故事。',after:'客庄故事。',changed:true,reasons:['客庄用字規範'],operations:[{type:'equal',text:'客'},{type:'delete',text:'莊'},{type:'insert',text:'庄'},{type:'equal',text:'故事。'}]}]}}}));
 await page.goto('/?user=writing-contract-'+crypto.randomUUID());await page.getByTestId('writing-desk-toggle').click();
 await page.getByTestId('ai-draft-topic').fill('阿婆的故事');await page.getByTestId('ai-draft-keywords').fill('客庄');
 await page.getByTestId('ai-draft-generate').click();
 await expect(page.getByTestId('ai-draft-panel').getByTestId('answer-source')).toHaveText('來源：翻譯');
 await page.getByText('逐句檢視與詞彙點查',{exact:true}).click();
 await page.getByRole('button',{name:'略過這句',exact:true}).last().click();
 await expect(page.getByTestId('ai-draft-preview')).toHaveValue('客庄故事。');
 await page.getByTestId('ai-draft-append').click();await expect(page.getByTestId('writing-draft')).toHaveValue('客庄故事。');
 await page.getByTestId('writing-draft').fill('客莊故事。');await page.getByTestId('polish-start').click();
 await expect(page.getByTestId('polish-diff').locator('del')).toHaveText('莊');
 await expect(page.getByTestId('polish-diff').locator('ins')).toHaveText('庄');
 await page.getByRole('button',{name:'保留原句',exact:true}).click();await expect(page.getByTestId('polish-preview')).toHaveValue('客莊故事。');
 await page.getByRole('button',{name:'接受這句',exact:true}).click();await page.getByTestId('polish-apply').click();
 await expect(page.getByTestId('writing-draft')).toHaveValue('客庄故事。');await page.getByTestId('polish-restore').click();
 await expect(page.getByTestId('writing-draft')).toHaveValue('客莊故事。');
});

test('governance page shows actual capabilities and protects admin access',async({page})=>{
 await page.goto('/research');await expect(page.getByText('四縣 · 可使用',{exact:true})).toBeVisible();
 await expect(page.getByText('詔安 · 建置中',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'覆核工作台',exact:true}).click();
 await page.getByLabel('管理／匯出金鑰').fill('invalid-test-token');await page.getByRole('button',{name:'讀取待審佇列'}).click();
 await expect(page.getByRole('status')).toContainText('admin_token_required');
 await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});

test('all machine candidates remain visible although only the first appears in the answer',async({page})=>{
 const words=['今晡日天時當好。','今晡日天時盡好。','今晡日好天。'];
 const candidates=words.map((word,index)=>({id:'mt-fixture-'+index,source_id:'mt-fixture-'+index,word,entry:word,meaning:'今天天氣很好',gloss:'今天天氣很好',source_type:'machine_translation',language:'hak',source_level:'MT',source_name:'GoHakka 新版翻譯 API',review_status:'未經覆核',license_status:'機器生成',dialect:'sixian',region:'未標示',probability:[.6,.3,.1][index],context:'原文',difference:'機器翻譯候選，未經人工覆核',rank_reason:'相對機率不是正確率',pinyin:{text:'',system:'未取得',dialect:'sixian',verified:false}}));
 await page.route('**/api/v2/assistant/sessions/*/messages*',route=>route.fulfill({json:{items:[{id:'mt-history',role:'assistant',content:words[0],created_at:new Date().toISOString(),finished_reason:'completed',citations:[],grounding_status:'no_hit',candidates}],has_more:false,next_before:null}}));
 await page.goto('/?user=machine-ui-'+crypto.randomUUID());await page.getByTestId('new-session').click();
 const evidence=page.getByTestId('answer-evidence').last();
 await expect(evidence.getByTestId('candidate-card')).toHaveCount(3);
 await expect(evidence.getByText('機器翻譯 · 未經覆核',{exact:true})).toHaveCount(3);
 await expect(evidence.getByTestId('citation-card')).toHaveCount(0);
 await expect(evidence).toContainText('不是正確率');
 await expect(evidence.getByTestId('answer-source')).toHaveText('來源：翻譯');
 await expect(evidence.getByRole('button',{name:'以客語朗讀此段'})).toHaveCount(3);
 await expect(evidence.getByLabel('朗讀腔調')).toHaveCount(3);
 await evidence.getByTestId('candidate-card').last().getByRole('button',{name:'選用此說法',exact:true}).click();
 await expect(evidence.getByRole('button',{name:'已選用',exact:true})).toBeVisible();
 await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});


test('Mandarin answers never get Hakka reading controls',async({page})=>{
 await page.route('**/api/v2/assistant/sessions/*/messages*',route=>route.fulfill({json:{items:[{id:'mandarin-history',role:'assistant',content:'這是介紹客家文化的華語回答。',units:[{index:0,language:'zh',text:'這是介紹客家文化的華語回答。'}],content_language:'zh',answer_source:'web',created_at:new Date().toISOString(),finished_reason:'completed',citations:[],candidates:[]}],has_more:false,next_before:null}}));
 await page.goto('/?user=mandarin-ui-'+crypto.randomUUID());await page.getByTestId('new-session').click();
 await expect(page.getByTestId('answer-source')).toHaveText('來源：網路');
 await expect(page.getByRole('button',{name:'以客語朗讀此段'})).toHaveCount(0);
 await expect(page.getByLabel('朗讀腔調')).toHaveCount(0);
});
