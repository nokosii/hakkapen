import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';

export const GET: RequestHandler = async ({ fetch }) => {
 try {
  const base = env.HAKKA_TESTUI_LOCAL_KB_URL || 'http://127.0.0.1:8051';
  const response = await fetch(`${base.replace(/\/$/, '')}/health`, { signal: AbortSignal.timeout(5000) });
  const result = await response.json();
  if (!response.ok || !result.available || result.sources?.length !== 1) throw new Error('unhealthy');
  return json({ ok: true, knowledgeSources: result.sources.length, dataVolumeMounted: result.dataVolumeMounted ?? null, translationCandidatesEnabled:result.translationCandidatesEnabled === true,knowledgeBackend:result.knowledge_backend ?? 'local_priority',remoteProfileConfigured:!!result.remote_profile_id }, { headers: { 'Cache-Control': 'no-store' } });
 } catch { return json({ ok: false }, { status: 503 }); }
};
