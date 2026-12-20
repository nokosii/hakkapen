import { config } from '$lib/server/config';
import { env } from '$env/dynamic/private';
import type { LayoutServerLoad } from './$types';

/** Whether the test site's login (#19) stands in front of this app (the front nginx sets the device). */
export const load: LayoutServerLoad = ({ locals }) => ({ guarded: config().guard, localChat: !!env.HAKKA_TESTUI_LOCAL_CHAT_URL, researchMode:env.HAKKA_RESEARCH_MODE === '1',
 visitorId: config().anonymousVisitors ? `visitor-${locals.loginId}` : null });
