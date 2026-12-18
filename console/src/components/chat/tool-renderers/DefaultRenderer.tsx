import type { ToolCallBlock } from '@agentscope-ai/agentscope/message';
import * as mime from 'mime-types';
import type { ReactNode } from 'react';

import { toolArgClass, toolLabelClass } from './_shared';
import type { TFunction, ToolCallWithResult } from './types';

export function defaultGetDisplayName(call: ToolCallBlock): string {
	return call.name;
}

export function defaultRenderConfirmBody(call: ToolCallBlock): ReactNode {
	return (
		<div className="w-full max-w-full overflow-hidden break-words">
			<div className="text-secondary-foreground">{call.input}</div>
		</div>
	);
}

/**
 * Default trigger line for tools without a custom `renderHeader` (e.g. MCP
 * tools): the generic "Call tool" label followed by the tool name rendered in
 * the shared argument style, so a nameless tool still reads as an action.
 */
export function defaultRenderHeader(pair: ToolCallWithResult, t: TFunction): ReactNode {
	return (
		<>
			<span className={toolLabelClass}>{t('tool.callGeneric')}</span>
			<span className={toolArgClass}>{defaultGetDisplayName(pair.call)}</span>
		</>
	);
}

/**
 * Default expandable body for stored history: the call and result IDs, the
 * stored call input and the stored output as text, whatever the state. A
 * running or call-only record keeps everything that was saved, in full: the
 * console shows every stored input and output without a height cap, and long
 * unbroken text (IDs, URLs, JSON) wraps instead of scrolling sideways.
 */
export function defaultRenderBody(pair: ToolCallWithResult, _t: TFunction): ReactNode {
	const { call, result } = pair;
	let output = '';
	if (result) {
		output =
			typeof result.output === 'string'
				? result.output
				: result.output
						.map((b) => {
							if (b.type === 'text') return b.text;
							const mainType = b.source.media_type.split('/')[0].toUpperCase();
							const ext = (mime.extension(b.source.media_type) || 'bin').toLowerCase();
							return `[${mainType}.${ext}]`;
						})
						.join('\n');
	}
	const text = [
		`${call.name} · ${call.id}`,
		call.input,
		result && `${result.name} · ${result.id} · ${result.state}`,
		output,
	]
		.filter(Boolean)
		.join('\n\n');

	return (
		<pre className="border rounded-sm bg-background p-2 text-xs overflow-auto whitespace-pre-wrap wrap-break-word">
			{text}
		</pre>
	);
}
