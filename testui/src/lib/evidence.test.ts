import {test,expect} from 'bun:test';
import {answerSource,replyLanguage,type Evidence} from './evidence';

test('labels the accepted stage rather than failed RAG attempts',()=>{
 const source_trace=[{stage:'ragflow_dictionary',status:'unavailable',adequate:false},{stage:'hakka_translate',status:'translated_context',adequate:false},{stage:'search_web',status:'found',adequate:true}];
 expect(answerSource({source_trace})).toBe('網路');
 expect(answerSource({answer_source:'translation'})).toBe('翻譯');
 expect(answerSource({answer_source:'rag'})).toBe('RAG 知識庫');
 expect(answerSource({})).toBe('');
});

test('does not infer Hakka from Han characters, a request or unrelated candidates',()=>{
 expect(replyLanguage({},'這是一篇華語故事。')).toBeUndefined();
 expect(replyLanguage({content_language:'zh'},'𠊎的故事')).toBe('zh');
 const candidates=[{word:'𠊎轉屋下。',language:'hak'}] as Evidence['candidates'];
 expect(replyLanguage({candidates},'𠊎轉屋下。')).toBe('hak');
 expect(replyLanguage({candidates},'華語解釋：𠊎轉屋下。')).toBeUndefined();
});
