/** Evidence and editing fields only; internal provider sessions stay server-side. */
export function publicWritingResult(result: Record<string, unknown>) {
 const allowed = ['text','terms','knowledge_matched','dialect','warnings','genre','audience','tone','citations','grounding_status','grounding_message','pinyin','candidates','normalizations','diff','prompt_version','alignment'];
 return Object.fromEntries(allowed.filter(key => key in result).map(key => [key,result[key]]));
}
export function ownerId(loginId: string | undefined) { return `visitor-${loginId ?? 'local'}`; }
