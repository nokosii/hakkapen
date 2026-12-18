export interface RagCandidate { id: string; text: string; source: string; chunkId: string; }
export const RETRIEVAL_TOOL = 'mcp__ragflow__ragflow_retrieval';
export const REVIEW_TOOLS = new Set([RETRIEVAL_TOOL, 'hakka_translate', 'hakka_to_chinese', 'search_web']);

function fingerprint(text: string) {
 let hash = 2166136261;
 for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
 return (hash >>> 0).toString(16);
}

function toolText(value: unknown): string {
 if (typeof value === 'string') return value;
 if (Array.isArray(value)) return value.map(toolText).filter(Boolean).join('\n');
 if (value && typeof value === 'object') {
  const row = value as Record<string, unknown>;
  return typeof row.text === 'string' ? row.text : toolText(row.content);
 }
 return '';
}

export function sourceCandidates(name: string, value: unknown): RagCandidate[] {
 if (name === RETRIEVAL_TOOL) return ragCandidates(value);
 if (name === 'hakka_translate' || name === 'hakka_to_chinese') {
  const text = toolText(value).trim();
  if (!/^(客語(?:（[^）]+）)?：|華語：)/.test(text)) return [];
  const source = text.includes('使用者校訂詞彙') ? '使用者校訂詞彙（翻譯工具查詞）' : '機器翻譯建議，待使用者確認';
  return [{ id: `${name}:${fingerprint(text)}`, text, source, chunkId: '' }];
 }
 if (name !== 'search_web') return [];
 let raw: unknown = value;
 if (!Array.isArray(value) || value.some(v => v && typeof v === 'object' && 'type' in v)) {
  try { raw = JSON.parse(toolText(value)); } catch { return []; }
 }
 if (!Array.isArray(raw)) return [];
 return raw.filter(row => row && typeof row.url === 'string' && /^https?:\/\//.test(row.url) && typeof row.snippet === 'string')
  .slice(0, 10).map(row => ({ id: `web:${fingerprint(JSON.stringify(row))}`, text: row.snippet,
   source: `網路資料：${typeof row.title === 'string' ? row.title : ''} ${row.url}`, chunkId: '' }));
}

/** Extract verbatim chunks, never manufacture translations from unlabelled prose. */
export function ragCandidates(value: unknown): RagCandidate[] {
 const found: RagCandidate[] = [];
 const seen = new Set<string>();
 function visit(item: unknown, depth = 0) {
  if (depth > 12 || found.length >= 10) return;
  if (typeof item === 'string') {
   try { visit(JSON.parse(item), depth + 1); } catch { /* plain prose is not a sourced candidate */ }
   return;
  }
  if (Array.isArray(item)) { item.slice(0, 50).forEach(v => visit(v, depth + 1)); return; }
  if (!item || typeof item !== 'object') return;
  const row = item as Record<string, unknown>;
  if (row.isError === true || row.success === false || typeof row.code === 'number' && row.code !== 0) return;
  const text = typeof row.content === 'string' ? row.content : typeof row.content_with_weight === 'string' ? row.content_with_weight : '';
  const source = typeof row.document_name === 'string' ? row.document_name : typeof row.docnm_kwd === 'string' ? row.docnm_kwd : '';
  const chunkId = String(row.chunk_id ?? row.id ?? '');
  if (text.trim() && source && text.length <= 20000) {
   const key = JSON.stringify([source, chunkId, text]);
   if (!seen.has(key)) { seen.add(key); found.push({ id: `${chunkId}:${fingerprint(key)}`, text, source, chunkId }); }
   return;
  }
  for (const key of ['data', 'chunks', 'content', 'text', 'output', 'result']) if (key in row) visit(row[key], depth + 1);
 }
 visit(value);
 return found;
}
