import type { ToolCallBlock } from '@agentscope-ai/agentscope/message';
import type { ReactNode } from 'react';

import { ToolCallRow } from './_shared';
import {
	defaultGetDisplayName,
	defaultRenderBody,
	defaultRenderConfirmBody,
	defaultRenderHeader,
} from './DefaultRenderer';
import type { TFunction, ToolCallWithResult, ToolRenderer } from './types';

// hakkaGPT's tools (translation, search, page reading) have no dedicated
// official renderer: every call uses the generic one, which shows the stored
// input and output in full.
const renderers: Record<string, ToolRenderer> = {};

function getRenderer(toolName: string): ToolRenderer {
	return renderers[toolName] ?? {};
}

export function getDisplayName(call: ToolCallBlock, t: TFunction): string {
	const r = getRenderer(call.name);
	return r.getDisplayName?.(call, t) ?? defaultGetDisplayName(call);
}

export function renderConfirmBody(call: ToolCallBlock, t: TFunction): ReactNode {
	const r = getRenderer(call.name);
	return r.renderConfirmBody?.(call, t) ?? defaultRenderConfirmBody(call);
}

/**
 * Render a single tool call as one collapsible row. The tool's renderer only
 * supplies the trigger-line `header` and the expandable `body`; the shared
 * `ToolCallRow` owns the collapsible shell, state icon and chevron. Falls back
 * to the `Default*` implementations for tools without a dedicated renderer.
 *
 * Stored history always keeps the generic body (IDs, stored input, state and
 * output) under a dedicated tool's own body, so nothing a dedicated renderer
 * leaves out — or omits for a running or call-only record — is hidden.
 */
export function renderToolCall(pair: ToolCallWithResult, t: TFunction): ReactNode {
	const r = getRenderer(pair.call.name);
	const header = r.renderHeader?.(pair, t) ?? defaultRenderHeader(pair, t);
	const stored = defaultRenderBody(pair, t);
	const own = r.renderBody?.(pair, t);
	const body =
		own != null && own !== false ? (
			<div className="flex flex-col gap-2">
				{own}
				{stored}
			</div>
		) : (
			stored
		);
	return <ToolCallRow key={pair.call.id} pair={pair} header={header} body={body} />;
}
