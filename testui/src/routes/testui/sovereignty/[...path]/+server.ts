import { env } from '$env/dynamic/private';
import { json, type RequestHandler } from '@sveltejs/kit';
import { ownerId } from '$lib/server/response-contract';
const paths: Record<string, { endpoint: string; method: string; admin?: boolean }> = {
 event:{endpoint:'/research/event',method:'POST'}, capabilities:{endpoint:'/sovereignty/capabilities',method:'GET'},
 export:{endpoint:'/research/export',method:'GET',admin:true}, report:{endpoint:'/governance/reports',method:'POST'},
 'my-reports':{endpoint:'/governance/my-reports',method:'GET'}, contribute:{endpoint:'/governance/contributions',method:'POST'},
 'admin/queue':{endpoint:'/governance/queue',method:'GET',admin:true}, 'admin/revise':{endpoint:'/governance/revise',method:'POST',admin:true},
 'admin/resolve':{endpoint:'/governance/resolve',method:'POST',admin:true},
 'admin/decide':{endpoint:'/governance/decide',method:'POST',admin:true},
 'admin/revoke-consent':{endpoint:'/governance/revoke-consent',method:'POST',admin:true}
};
const handle: RequestHandler = async ({ request, params, locals, url, fetch }) => {
 let route = paths[params.path ?? ''];
 if (/^history\/[a-zA-Z0-9_-]{1,128}$/.test(params.path ?? '')) route = { endpoint:'/governance/' + params.path,method:'GET' };
 if (!route || request.method !== route.method) return json({ error:'not_found' },{status:404});
 const base = env.HAKKA_TESTUI_LOCAL_KB_URL || 'http://127.0.0.1:8051';
 const authorization = route.admin ? request.headers.get('authorization') || '' : 'Bearer ' + (env.HAKKA_LOCAL_API_KEY || 'local-prototype');
 if (route.admin && !authorization.startsWith('Bearer ')) return json({error:'admin_token_required'},{status:401});
 const endpoint = route.endpoint + (params.path === 'export' ? '?' + new URLSearchParams({format:url.searchParams.get('format') || 'json'}) : '');
 try {
  const response = await fetch(base.replace(/\/$/,'') + endpoint, {method:route.method,
   headers:{Authorization:authorization,'Content-Type':'application/json','X-Hakka-Owner':ownerId(locals.loginId)},
   body:route.method === 'POST' ? await request.text() : undefined, signal:AbortSignal.timeout(20000)});
  return new Response(response.body,{status:response.status,headers:{'Content-Type':response.headers.get('content-type') || 'application/json',
   'Cache-Control':'no-store', ...(response.headers.get('content-disposition') ? {'Content-Disposition':response.headers.get('content-disposition')!} : {})}});
 } catch { return json({error:'service_unavailable'},{status:503}); }
};
export const GET = handle;
export const POST = handle;
