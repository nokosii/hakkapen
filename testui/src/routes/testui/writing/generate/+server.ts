import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';

export const POST: RequestHandler = async ({ request, fetch }) => {
 let body;
 try { body = await request.json(); } catch { return json({ message: '無法讀取主題與關鍵字。' }, { status: 400 }); }
 if (body && typeof body === 'object') {
  body = { ...body, genre: body.genre ?? 'prose', audience: body.audience ?? '', tone: body.tone ?? '自然親切' };
 }
 if (typeof body?.topic !== 'string' || !body.topic.trim() || Array.from(body.topic).length > 150 ||
     typeof body?.keywords !== 'string' || !body.keywords.trim() || Array.from(body.keywords).length > 500 ||
     !['sixian', 'hailu'].includes(body.dialect) || ![150, 250, 400].includes(body.length) ||
     !['student', 'teacher', 'writer', 'researcher'].includes(body.role) || !['prose', 'story', 'poetry'].includes(body.genre) ||
     typeof body.audience !== 'string' || Array.from(body.audience).length > 120 || typeof body.tone !== 'string' || Array.from(body.tone).length > 80) {
  return json({ message: '請確認主題、關鍵字、腔調、篇幅與文體；寫作對象最多 120 字，語氣最多 80 字。' }, { status: 400 });
 }
 try {
  const base = env.HAKKA_TESTUI_LOCAL_KB_URL || 'http://127.0.0.1:8051';
  const response = await fetch(`${base.replace(/\/$/, '')}/writing/generate`, {
   method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
   signal: AbortSignal.any([request.signal, AbortSignal.timeout(300000)])
  });
  const result = await response.json();
  return json(response.ok ? { text: result.text, terms: result.terms, dialect: result.dialect, warnings: result.warnings,
   genre: result.genre, audience: result.audience, tone: result.tone } :
   { message: result.message || 'AI 客語草稿暫時無法產生，原稿未更動。' }, { status: response.status, headers: { 'Cache-Control': 'no-store' } });
 } catch { return json({ message: '文稿產生連線中斷或逾時，原稿未更動。請稍後重試。' }, { status: 503 }); }
};
