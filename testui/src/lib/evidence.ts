export type Pinyin = { system: string; dialect: string; text: string; verified: boolean; requested?: boolean };
export type Citation = { source_id: string; entry_id?: string; source_name: string; entry: string; display_entry?: string; attribution?: string; gloss: string; dialect: string; region: string; source_level: string; license_status: string; review_status: string; source_type: string; source_row?: number; version?: number; url?: string; pinyin: Pinyin; binding?:string; collection_id?:string; collection_name?:string; document_id?:string };
export type Candidate = Citation & { id: string; word: string; meaning: string; context: string; difference: string; rank_reason: string; relevance_score?: number; probability?: number | null; language?: string };
export type Evidence = { answer_source?:string; content_language?:string; source_trace?:{stage:string;status:string;adequate:boolean}[]; translation_notice?:string; citations?: Citation[]; grounding_status?: string; grounding_message?: string; pinyin?: Pinyin; candidates?: Candidate[]; prompt_version?: string; alignment?: {id:string;han:string;pinyin:string;zh:string;verified:boolean}[] };

/** The source of the accepted answer, never every service that was attempted. */
export function answerSource(data:Evidence):string {
 const labels:Record<string,string>={rag:'RAG 知識庫',translation:'翻譯',web:'網路'};
 if(data.answer_source && labels[data.answer_source]) return labels[data.answer_source];
 const accepted=data.source_trace?.filter(row=>row.adequate && ['matched','translated','found'].includes(row.status)).at(-1);
 if(accepted) {
  if(['ragflow_dictionary','ragflow_collections','mcp__ragflow__ragflow_retrieval'].includes(accepted.stage)) return labels.rag;
  if(accepted.stage==='hakka_translate') return labels.translation;
  if(accepted.stage==='search_web') return labels.web;
 }
 if(data.citations?.some(row=>row.source_type==='web')) return labels.web;
 if(data.candidates?.some(row=>row.source_type==='machine_translation')) return labels.translation;
 if(data.citations?.some(row=>row.source_type==='knowledge')) return labels.rag;
 return '';
}

/** No character-based language guessing: require provenance for the whole text. */
export function replyLanguage(data:Evidence,text:string):string|undefined {
 if(data.content_language) return data.content_language;
 return data.candidates?.find(row=>row.word.trim()===text.trim())?.language;
}
export type Diff = { similarity: number; substantive_change: boolean; message: string; sentences: {id:string;before:string;after:string;changed:boolean;operations:{type:string;text:string}[];reasons:string[]}[] };
