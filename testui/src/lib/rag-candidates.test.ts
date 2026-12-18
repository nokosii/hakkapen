import { expect, test } from 'bun:test';
import { ragCandidates, sourceCandidates } from './rag-candidates';

test('preserves sourced chunks through MCP text/JSON wrappers and deduplicates', () => {
 const chunk = { id: 'bird-1', content: '啄木鳥：啄樹鳥', document_name: '鳥類詞彙' };
 const result = ragCandidates([{ type: 'text', text: JSON.stringify({ data: { chunks: [chunk, chunk] } }) }]);
 expect(result).toHaveLength(1);
 expect(result[0].text).toBe(chunk.content);
 expect(result[0].source).toBe('鳥類詞彙');
 expect(result[0].id).toBe(ragCandidates({ chunks: [chunk] })[0].id);
});

test('no fabricated candidates from unstructured, unsourced or failed results', () => {
 for (const value of ['啄樹鳥', { content: '猜測答案' }, { data: { chunks: [] } }, null]) expect(ragCandidates(value)).toEqual([]);
});

test('limits results and supports RAGFlow content_with_weight/document names', () => {
 const result = ragCandidates({ chunks: Array.from({ length: 20 }, (_, i) => ({ id: i, content_with_weight: `詞${i}`, docnm_kwd: '字典' })) });
 expect(result).toHaveLength(10);
 expect(result[0].text).toBe('詞0');
});

test('labels translation suggestions and rejects failure messages', () => {
 const result = sourceCandidates('hakka_translate', [{ type: 'text', text: '客語（四縣）：啄樹鳥' }]);
 expect(result[0].source).toContain('機器翻譯建議');
 expect(sourceCandidates('hakka_translate', 'HTTP 錯誤 401')).toEqual([]);
 expect(sourceCandidates('hakka_to_chinese', '華語：你好')[0].text).toBe('華語：你好');
});

test('web candidates retain their snippet and source URL', () => {
 const result = sourceCandidates('search_web', [{ type: 'text', text: JSON.stringify([{ title: '詞條', url: 'https://example.org/entry', snippet: '原始說明' }]) }]);
 expect(result[0].source).toContain('https://example.org/entry');
 expect(result[0].text).toBe('原始說明');
});
