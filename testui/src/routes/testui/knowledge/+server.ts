import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';

export const GET: RequestHandler = async ({ url, fetch }) => {
 const question = url.searchParams.get('question')?.trim();
 if (!question || question.length > 1000) return json({ error: 'invalid_question' }, { status: 400 });
 try {
  const base = env.HAKKA_TESTUI_LOCAL_KB_URL || 'http://127.0.0.1:8051';
  const response = await fetch(`${base.replace(/\/$/, '')}/search?${new URLSearchParams({ question })}`, { signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error('knowledge_unavailable');
  return json(await response.json(), { headers: { 'Cache-Control': 'no-store' } });
 } catch { return json({ error: 'knowledge_unavailable' }, { status: 503 }); }
};
