export type Interactions = { event: (name: string, payload?: Record<string, unknown>) => void; meta: () => { session_id: string; research_consent: boolean } };
export const NO_INTERACTIONS: Interactions = { event: () => {}, meta: () => ({ session_id: '', research_consent: false }) };
