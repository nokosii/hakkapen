import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';
import { publicWritingResult, ownerId } from '$lib/server/response-contract';

export const POST: RequestHandler = async ({ request, fetch, locals }) => {
 let body;
 try { body = await request.json(); } catch { return json({ message: '無法讀取草稿。' }, { status: 400 }); }
 if (typeof body?.draft !== 'string' || !body.draft.trim() || Array.from(body.draft).length > 8000 || !['student', 'teacher', 'writer', 'researcher'].includes(body.role)) {
  return json({ message: '請提供 1 至 8,000 字的草稿與書寫身分。' }, { status: 400 });
 }
 try {
  const base = env.HAKKA_TESTUI_LOCAL_KB_URL || 'http://127.0.0.1:8051';
  const response = await fetch(`${base.replace(/\/$/, '')}/writing/polish`, {
   method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hakka-Owner':ownerId(locals.loginId) },
   body: JSON.stringify(body), signal: AbortSignal.timeout(180000)
  });
  const result = await response.json();
  // Internal remote session/tool metadata stays on the local backend.
  return json(response.ok ? publicWritingResult(result) : { message: result.message || '潤稿服務暫時無法使用，原稿未更動。' }, { status: response.status, headers: { 'Cache-Control': 'no-store' } });
 } catch { return json({ message: '潤稿連線中斷或逾時，原稿未更動。請稍後重試。' }, { status: 503 }); }
};
