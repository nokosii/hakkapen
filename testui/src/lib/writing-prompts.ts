/** Shared prompt templates. Building a prompt does not send a model request. */
export const writingUses = [
 { id: 'vocabulary', title: '詞彙查詢', detail: '查詞義、近義詞與文化詞的使用情境', label: '想查的詞或意思', example: '形容火上加油，有哪些客語說法？', contextExample: '朋友正在生氣，我想提醒旁人別再說刺激他的話。', contextHint: '說明誰在什麼場合使用這個詞，以及想表達的意思或語氣。' },
 { id: 'sentence', title: '文句翻譯', detail: '保留原意，逐句對照華語與客語', label: '要翻譯的文句', example: '明天下午三點，我在市場門口等你。', contextExample: '我傳訊息給阿婆，約好明天在市場見面，希望口氣自然、清楚。', contextHint: '交代誰對誰說、彼此關係與語氣；出現「我們」時可補充是否包含聽話者。' },
 { id: 'grammar', title: '語法查詢', detail: '用規則、例句與對照理解句型', label: '想了解的句型或問題', example: '「分」在給予句與被動句中的用法有何不同？', contextExample: '國中客語課要區分「把書給同學」與「書被同學拿走」，學生常混淆施事與受事。', contextHint: '說明學習者程度、遇到的語法困難，以及希望對照的使用情境。' },
 { id: 'examples', title: '造句', detail: '把查到的詞放進敘述、對話與文章', label: '要練習的詞或句型', example: '請用「硬頸」寫生活敘述、人物對話與散文句。', contextExample: '描寫一位遇到困難仍堅持把菜種好的阿公，讓國小學生看得懂。', contextHint: '提供人物、事件、讀者與語氣，讓例句放在具體生活場景中。' },
 { id: 'daily', title: '日常生活翻譯', detail: '依說話對象調整提醒、購物與生活對話', label: '想說的話或生活情境', example: '今天外面會下雨，出門記得帶傘。晚上回家再一起吃飯。', contextExample: '阿婆早上提醒準備出門上班的孫女帶傘，語氣關心、不責備。', contextHint: '交代購物、問路、提醒或家庭對話的場合，以及說話雙方的關係。' },
 { id: 'literature', title: '文學創作', detail: '從自己的素材安排視角、節奏與人物聲音', label: '生活素材、原話或草稿', example: '星期五傍晚，孫女下班到市場找賣菜的阿婆。濕雨衣搭在菜籃上，秤砣碰到桌沿。阿婆問吃飯了沒，孫女還在回公司的手機訊息，最後接過菜籃。', contextExample: '用成年孫女的第一人稱回望雨天市場，寫給離鄉的客家青年，語氣含蓄、溫暖。', contextHint: '補充敘事視角、時空、讀者與氛圍；實際人物和事件請填在下方素材欄。' },
 { id: 'research', title: '研究輔助', detail: '整理研究問題、文獻與可定位的語料', label: '研究問題或已取得的材料', example: '比較四縣與海陸的雙賓句。先協助界定語料範圍，設計標註欄位與訪談情境題。', contextExample: '研究所語言學課程規劃比較苗栗四縣與新竹海陸長輩的口述語料，目前尚在訪談設計階段。', contextHint: '交代研究目的、地區、時期、對象及已掌握的材料，協助界定可查證範圍。' },
 { id: 'history', title: '客家文史典故', detail: '認識客庄歷史、人物故事與文化典故', label: '想了解的文史主題、人物或典故', example: '請介紹客庄「擐雞酒」習俗的由來、文化意義與地區差異。', contextExample: '為第一次參加客庄新生兒賀喜活動的高中生準備導覽，想分清文獻記載與地方口述版本。', contextHint: '說明在哪裡聽到這個說法、涉及的年代或地區，以及想向誰介紹。' }
] as const;
export type WritingUse = typeof writingUses[number]['id'];
export type PromptInput = { task: WritingUse; dialect: '四縣' | '海陸'; content: string; context: string; audience: string; depth: '簡明說明' | '比較用法' | '研究整理'; direction: '華語轉客語' | '客語轉華語'; language: '客語文章' | '保留客家生活感的華語文章' };
export function buildWritingPrompt(input: PromptInput): string {
 const content = input.content.trim(); if (!content) return '';
 const shared = [`任務：${writingUses.find(use => use.id === input.task)!.title}`, `客語腔調：${input.dialect}。`, '客家主體原則（sovereignty-1）：以客家人的生活與語境理解問題；文化習俗交代地方脈絡，必要時提醒禮俗，歷史議題保留多元觀點。沒有可靠來源就明示，不補造禁忌、歷史或客語說法。'];
 if (input.context.trim()) shared.push(`情境：${input.context.trim()}`, '請以這個情境決定回答及例句的人物、場合、語氣與說明程度，並保持下方原始內容的意思；不要忽略情境或擅自補造史實。');
 if (input.audience.trim()) shared.push(`讀者或說話對象：${input.audience.trim()}`);
 const instructions: Record<WritingUse, string> = {
  vocabulary: '請依情境查詢詞義與適合的客語說法，先直接回答，再解釋用法並提供2個例句。若有近義詞，說明語氣與適用對象的差異。文化詞請說明地區、使用場合與參與者。',
  sentence: `請將以下文句做${input.direction}，呈現原文與逐句譯文，保留人物、時間、地點、數量、否定及語氣，說明重要的語序調整。`,
  grammar: '請先用華語說明句型的意思、語序與適用條件，再列2個例句及1個需要修訂的對照句。標出動詞、施事與受事，說明修改理由，再用新情境出一題練習。',
  examples: '請依這個詞或句型，分別寫一句生活敘述、一句人物對話及一句散文描寫。每句附華語意思，說明詞彙搭配與語氣差異，最後出一題填空練習。',
  daily: `請依情境做${input.direction}，提供自然的生活說法及較溫和的說法，附逐句對照。保留說話者關係、時間與動作，說明禮貌及提醒語氣如何調整。`,
  literature: `請根據我的素材協助寫作，目標是${input.language}。先提出敘事角度與段落安排，等我確認後再寫約300字短文。保留人物原話、動作與生活細節，以視角、節奏與留白呈現感受。只使用我提供的事件及家族背景，說明採用哪些材料。`,
  research: '請先將問題整理成可研究的對象、時期、地區、腔調與文本範圍，再列資料欄位與分析步驟。整理文獻時附可查的作者、年份、題名與DOI或出版頁，說明與研究問題的關聯。語料保留原句及來源位置，生成例句另行標示，假設留待資料檢驗。',
  history: '請說明這個客家文史主題、人物或典故的時代與地區背景、由來、故事脈絡及文化意義，解釋相關客語詞彙。區分有文獻依據的史實、民間傳說與地方口述；若有不同版本或地區差異，請分別說明，不將傳說當作史實。資料不足的部分請明確說明，不編造年代、人物或故事。'
 };
 const depth = input.depth === '簡明說明' ? '回答以重點及例子說明，使用容易理解的華語。' : input.depth === '比較用法' ? '請比較相關說法的意思、語氣與適用情境，用表格整理差異。' : '請整理可查依據與來源位置，區分資料原文、分析與待查項目。';
 return [...shared, instructions[input.task], depth, '優先查詢客語熟語典與知識庫，依取得的資料回答；資料不足時依序使用翻譯，最後才搜尋網路。不得編造客語詞彙、例句依據或文獻。拼音只在我要求時提供。', `我的內容：\n${content}`].join('\n\n');
}
