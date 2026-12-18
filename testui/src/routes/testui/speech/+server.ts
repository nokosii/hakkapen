import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';
import { mintedUsers } from '$lib/server/minted-users';

export const POST: RequestHandler = async ({ request, locals, fetch }) => {
 if (mintedUsers.hasEnded(locals.loginId)) return json({ error: 'login_required' }, { status: 401 });
 let body;
 try { body = await request.json(); } catch { return json({ error: 'invalid_request' }, { status: 400 }); }
 if (!body || typeof body.text !== 'string' || !body.text.trim() || Array.from(body.text).length > 300 || !['sixian', 'hailu'].includes(body.dialect)) {
  return json({ error: 'invalid_request' }, { status: 400 });
 }
 const token = env.GOHAKKA_TTS_TOKEN || env.GOHAKKA_TOKEN;
 if (!token) return json({ error: 'speech_not_configured' }, { status: 503 });
 const form = new FormData();
 form.set('text', body.text.replace(/\*/g, '').replace(/\d/g, (digit: string) => '零一二三四五六七八九'[Number(digit)]));
 form.set('dialectCode', body.dialect);
 form.set('sourceCode', 'hak');
 form.set('refId', 'ov-default-selaie-kiwi');
 try {
  const response = await fetch('https://api.gohakka.org/v3/pro/audio/speech', {
   method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form,
   signal: AbortSignal.any([request.signal, AbortSignal.timeout(60000)])
  });
  if (response.status === 401 || response.status === 403) {
   await response.body?.cancel();
   // The server's speech credential failed; this is not an expired browser login.
   return json({ error: 'speech_unauthorized' }, { status: 503 });
  }
  if (!response.ok) throw new Error('speech_failed');
  const result = await response.json();
  if (!result.success || typeof result.data?.audioBase64 !== 'string') throw new Error('speech_failed');
  const encoded = result.data.audioBase64.replace(/^data:audio\/[^;]+;base64,/, '');
  const bytes = Buffer.from(encoded, 'base64');
  if (!bytes.length) throw new Error('speech_failed');
  const type = bytes.subarray(0, 4).toString() === 'RIFF' ? 'audio/wav' : 'audio/mpeg';
  return new Response(bytes, { headers: { 'Content-Type': type, 'Cache-Control': 'no-store' } });
 } catch { return json({ error: 'speech_unavailable' }, { status: 502 }); }
};
