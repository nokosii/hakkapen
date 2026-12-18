import { json, type RequestHandler } from '@sveltejs/kit';

/** Feedback was cancelled by the user. Keep old records, reject new writes. */
export const POST: RequestHandler = async () => json({ error: 'feedback_disabled' }, { status: 410 });
