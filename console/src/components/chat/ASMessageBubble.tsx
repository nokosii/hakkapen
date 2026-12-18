import { ReplyFinishedReason } from '@agentscope-ai/agentscope/event';
import type {
	ContentBlock,
	DataBlock,
	Msg,
	TextBlock,
	ThinkingBlock,
	ToolResultBlock,
} from '@agentscope-ai/agentscope/message';
import {
	ArrowDown,
	ArrowUp,
	Check,
	CheckCircle,
	ChevronRight,
	Copy,
	FileImage,
	FileText,
	FileVideo2,
	TriangleAlert,
} from 'lucide-react';
import * as mime from 'mime-types';
import { memo, useState } from 'react';

import { renderToolCall } from './tool-renderers';
import { countDiffStats, DiffStats, getResultDiff } from './tool-renderers/_shared';
import type { TFunction, ToolCallWithResult } from './tool-renderers/types';
import { Markdown } from '@/components/markdown';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import {
	Attachment,
	AttachmentContent,
	AttachmentDescription,
	AttachmentGroup,
	AttachmentMedia,
	AttachmentTitle,
} from '@/components/ui/attachment.tsx';
import { Badge } from '@/components/ui/badge';
import { Bubble, BubbleContent } from '@/components/ui/bubble.tsx';
import { Button } from '@/components/ui/button';
import {
	Collapsible,
	CollapsibleContent,
	CollapsibleTrigger,
} from '@/components/ui/collapsible.tsx';
import { Message, MessageFooter, MessageContent } from '@/components/ui/message';
import { RawView } from '@/console/Facts';
import { elapsed } from '@/console/format';
import { useTranslation } from '@/i18n/useI18n';
import { cn } from '@/lib/utils';
import { copyToClipboard, formatNumber } from '@/utils/common';
import 'streamdown/styles.css';

/**
 * A run of *consecutive* tool calls (of any name) collapsed into a single
 * container, each call paired to its result. The one aggregated summary/fold
 * renders here; every call inside is dispatched to its dedicated per-tool
 * renderer via `renderToolCall`.
 */
interface ToolCallGroupBlock {
	type: 'tool_call_group';
	calls: ToolCallWithResult[];
	created_at?: string;
	finished_at?: string;
}

type ExtendedContentBlock = ContentBlock | ToolCallGroupBlock;

/**
 * Pair every tool_call with its tool_result (by id) and collect *consecutive*
 * tool calls into a single `tool_call_group`, regardless of tool name — so a
 * run like `[Read, Read, Edit, some_mcp_tool]` becomes one collapsible
 * container. Non-tool blocks (text, thinking, data, ...) break the run and
 * pass through unchanged at their original position.
 *
 * Results may arrive after their calls — concurrent tool use lays content out
 * as `[call_A, call_B, result_A, result_B]` — so calls are paired by id in a
 * first pass before the run is assembled.
 */
function groupToolCalls(content: ContentBlock[]): ExtendedContentBlock[] {
	// Pass 1: pair calls ↔ results by id; remember non-tool blocks in order.
	const callMap = new Map<string, ToolCallWithResult>();
	const ordering: Array<
		| { type: 'tool'; id: string }
		| { type: 'other'; block: ContentBlock }
		| { type: 'orphan'; block: ToolResultBlock }
	> = [];

	for (const block of content) {
		if (block.type === 'tool_call') {
			callMap.set(block.id, { call: block });
			ordering.push({ type: 'tool', id: block.id });
		} else if (block.type === 'tool_result') {
			const matching = callMap.get(block.id);
			if (matching) matching.result = block;
			else ordering.push({ type: 'orphan', block });
		} else {
			ordering.push({ type: 'other', block });
		}
	}

	// Pass 2: walk the ordering, accumulating consecutive calls into one group.
	const result: ExtendedContentBlock[] = [];
	let current: ToolCallWithResult[] = [];
	const flush = () => {
		if (current.length === 0) return;
		result.push({ type: 'tool_call_group', calls: current });
		current = [];
	};

	for (const item of ordering) {
		if (item.type === 'other') {
			flush();
			result.push(item.block);
		} else if (item.type === 'orphan') {
			// Orphan result (no matching call): its own group, kept at its stored position.
			flush();
			const block = item.block;
			result.push({
				type: 'tool_call_group',
				calls: [
					{
						call: {
							type: 'tool_call',
							id: block.id,
							name: block.name,
							input: '',
							state: 'finished' as const,
							created_at: block.created_at,
							finished_at: block.finished_at,
						},
						result: block,
					},
				],
			});
		} else {
			const entry = callMap.get(item.id);
			if (entry) current.push(entry);
		}
	}
	flush();

	return result;
}

/**
 * Copies the message's text to the clipboard, flipping to a check mark
 * for a moment so the click has visible feedback. Hidden until the
 * message is hovered on pointer devices; always visible on touch.
 */
function CopyButton({ text }: { text: string }) {
	const { t } = useTranslation();
	const [copied, setCopied] = useState(false);

	const handleCopy = async () => {
		if (!(await copyToClipboard(text))) return;
		setCopied(true);
		setTimeout(() => setCopied(false), 2000);
	};

	return (
		<Button
			variant="ghost"
			size="icon-xs"
			className="text-muted-foreground md:opacity-0 group-hover/message:opacity-100 focus-visible:opacity-100"
			tooltip={t('messageBubble.copy')}
			aria-label={t('messageBubble.copy')}
			onClick={handleCopy}
		>
			{copied ? <Check /> : <Copy />}
		</Button>
	);
}

const MCP_TOOL_PREFIX = 'mcp__';

// Task-management tools are all surfaced under one "updated todos" summary.
const TODO_TOOLS = new Set(['TaskGet', 'TaskUpdate', 'TaskList', 'TaskCreate']);

/**
 * Bucket a group's calls into per-category counts and total inserted/deleted
 * lines (from Edit/Write result diffs), then build the localized collapsible
 * title. Categories are appended in a fixed order — Bash, Read, Edit/Write,
 * Search (Grep/Glob), Todo, MCP — each omitted when its count is zero. If
 * nothing matches a known category, a generic "called N tools" fallback is used.
 */
function summarizeToolGroup(calls: ToolCallWithResult[], t: TFunction) {
	let nBash = 0;
	let nRead = 0;
	let nEdit = 0;
	let nSearch = 0;
	let nTodo = 0;
	let nMCP = 0;
	let insertions = 0;
	let deletions = 0;

	for (const { call, result } of calls) {
		const name = call.name;
		if (name === 'Bash') {
			nBash += 1;
		} else if (name === 'Read') {
			nRead += 1;
		} else if (name === 'Edit' || name === 'Write') {
			nEdit += 1;
			// Sum the real +/- line changes from the backend-provided diff.
			const diff = result ? getResultDiff(result) : undefined;
			if (diff) {
				const stats = countDiffStats(diff);
				insertions += stats.insertions;
				deletions += stats.deletions;
			}
		} else if (name === 'Grep' || name === 'Glob') {
			nSearch += 1;
		} else if (TODO_TOOLS.has(name)) {
			nTodo += 1;
		} else if (name.startsWith(MCP_TOOL_PREFIX)) {
			nMCP += 1;
		}
	}

	const parts: string[] = [];
	if (nBash > 0) parts.push(t('tool.summary.bash', { count: nBash }));
	if (nRead > 0) parts.push(t('tool.summary.read', { count: nRead }));
	if (nEdit > 0) parts.push(t('tool.summary.edit', { count: nEdit }));
	if (nSearch > 0) parts.push(t('tool.summary.search', { count: nSearch }));
	if (nTodo > 0) parts.push(t('tool.summary.todo', { count: nTodo }));
	if (nMCP > 0) parts.push(t('tool.summary.mcp', { count: nMCP }));

	const joined =
		parts.length > 0
			? parts.join(t('tool.summary.separator'))
			: t('tool.summary.fallback', { count: calls.length });
	// Sentence-case only the very first letter (each i18n part is lower-cased
	// so commas don't introduce mid-sentence capitals in English; a no-op for
	// scripts without letter case such as Chinese).
	const title = joined.length > 0 ? joined[0].toUpperCase() + joined.slice(1) : joined;

	return { title, insertions, deletions };
}

interface MessageBubbleProps {
	message: Msg;
}

/**
 * A message bubble component that displays a chat message.
 *
 * Running state is derived from `message.finished_at`: a missing or null
 * `finished_at` means the agent is still producing this reply. The bottom
 * status row shows a single left-aligned badge laid out as
 * `[state-icon] [duration] [↑in ↓out]`:
 *   - State icon: spinning `Loader2` while running, static `CheckCircle`
 *     once finished.
 *   - Duration is `now - created_at` while running (ticking each second),
 *     `finished_at - created_at` once complete.
 *   - Token counts only appear once `usage` is populated with non-zero
 *     values — typically after the message finishes.
 *
 * When `content` is empty and the message is still running, the bubble
 * body is omitted entirely so only the bottom status row renders.
 */
function ASMessageBubbleComponent({ message }: MessageBubbleProps) {
	const isUser = message.role === 'user';
	const { t } = useTranslation();

	const isRunning = !message.finished_at;
	// Each count is shown on its own: a missing, null or 0 count has no arrow.
	const inputTokens = message.usage?.input_tokens ?? 0;
	const outputTokens = message.usage?.output_tokens ?? 0;

	const blocks = groupToolCalls(message.content);

	// What the copy button hands over — the prose of the message, without
	// the tool calls and attachments around it.
	const plainText = message.content
		.filter((b): b is TextBlock => b.type === 'text')
		.map((b) => b.text)
		.join('\n\n');

	// Stored history is static: an unfinished reply shows no duration rather
	// than a clock counting from its start.
	const elapsedText = isRunning
		? null
		: elapsed(
				Math.max(
					0,
					(new Date(message.finished_at!).getTime() -
						new Date(message.created_at).getTime()) /
						1000,
				),
			);

	return (
		<Message align={isUser ? 'end' : 'start'} data-role={message.role}>
			<MessageContent>
				{blocks
					.filter((block) => block.type !== 'data')
					.map((block, index) => (
						<Bubble key={index} variant={isUser ? 'muted' : 'ghost'}>
							<BubbleContent>
								<ASBlock block={block} />
							</BubbleContent>
						</Bubble>
					))}
				{message.finished_reason === ReplyFinishedReason.ERROR && (
					<Alert
						variant="destructive"
						className="m-2 w-[calc(100%-1rem)] border-red-200 bg-red-50 text-destructive dark:border-red-900 dark:bg-red-950 dark:text-red-50"
					>
						<TriangleAlert />
						<AlertTitle>{t('messageBubble.error.title')}</AlertTitle>
						<AlertDescription>
							{t(`messageBubble.error.${message.error?.type ?? 'unknown'}`, {
								defaultValue:
									message.error?.message ?? t('messageBubble.error.unknown'),
							})}
						</AlertDescription>
					</Alert>
				)}
				<AttachmentGroup className="max-w-full">
					{blocks
						.filter((block) => block.type === 'data')
						.map((block, index) => (
							<ASBlock block={block} key={index} />
						))}
				</AttachmentGroup>
				{message.role === 'user' ? (
					<MessageFooter className="flex-wrap gap-y-1">
						<span className="text-xs text-muted-foreground font-mono break-all">{message.id}</span>
						{plainText && <CopyButton text={plainText} />}
					</MessageFooter>
				) : (
					<MessageFooter className="gap-1 font-mono flex-wrap">
						<span className="text-xs text-muted-foreground font-mono break-all">{message.id}</span>
						<Badge variant="secondary">
							{!isRunning && <CheckCircle data-icon="inline-start" />}
							{elapsedText && (
								<span className="tabular-nums tracking-tighter">{elapsedText}</span>
							)}
							{inputTokens > 0 && (
								<>
									<ArrowUp data-icon="inline-start" className="ml-1" />
									<span className="tabular-nums">{formatNumber(inputTokens)}</span>
								</>
							)}
							{outputTokens > 0 && (
								<>
									<ArrowDown data-icon="inline-start" className="ml-1" />
									<span className="tabular-nums">{formatNumber(outputTokens)}</span>
								</>
							)}
						</Badge>
						{plainText && <CopyButton text={plainText} />}
					</MessageFooter>
				)}
			</MessageContent>
		</Message>
	);
}

/**
 * Memoised: a streaming reply publishes a new `Msg` object on every delta
 * (see ``useMessages``) while the messages around it keep their identity,
 * so only the bubble that actually changed re-renders. A message mutated
 * in place would therefore *not* repaint — new content has to arrive as a
 * new object.
 */
export const ASMessageBubble = memo(ASMessageBubbleComponent);

/**
 * A thinking block with a static "thinking for Xs" header, computed from the
 * stored timestamps; an unfinished block shows no duration.
 */
function ThinkingBlockView({ block }: { block: ThinkingBlock }) {
	const { t } = useTranslation();
	const isRunning = !block.finished_at;

	// A finished block that took 0.04s reads "0.0s": only an unfinished one has no duration.
	const elapsedText = isRunning
		? null
		: elapsed(
				Math.max(
					0,
					(new Date(block.finished_at!).getTime() - new Date(block.created_at).getTime()) /
						1000,
				),
			);
	return (
		<Collapsible>
			<CollapsibleTrigger asChild>
				<button
					type="button"
					className={cn(
						'group w-full flex items-center gap-2 text-left text-sm text-muted-foreground cursor-pointer',
					)}
				>
					<span>
						{t(
							elapsedText === null
								? 'messageBubble.thinking'
								: 'messageBubble.thinkingFor',
							{ duration: elapsedText },
						)}
					</span>
					<ChevronRight className="hidden group-hover:flex group-data-[state=open]:flex size-3 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
				</button>
			</CollapsibleTrigger>
			<CollapsibleContent asChild>
				<Markdown
					animated
					isAnimating={false}
					className="text-muted-foreground bg-muted p-2 rounded text-sm"
				>
					{block.thinking}
				</Markdown>
			</CollapsibleContent>
		</Collapsible>
	);
}

interface ASBlockProps {
	block: ExtendedContentBlock;
}

export function ASBlock({ block, ...props }: ASBlockProps) {
	const { t } = useTranslation();

	switch (block.type) {
		case 'text':
			return (
				<Markdown animated isAnimating={false} {...props}>
					{block.text}
				</Markdown>
			);
		case 'data': {
			const dataType = block.source.media_type.split('/')[0];
			switch (dataType) {
				case 'image':
					return (
						<Attachment>
							<AttachmentMedia variant={'icon'}>
								<FileImage />
							</AttachmentMedia>
							<AttachmentContent>
								<AttachmentTitle>{block.name}</AttachmentTitle>
								<AttachmentDescription>
									{(
										mime.extension(block.source.media_type) || 'bin'
									).toUpperCase()}
								</AttachmentDescription>
							</AttachmentContent>
						</Attachment>
					);
				case 'video':
					return (
						<Attachment>
							<AttachmentMedia variant={'icon'}>
								<FileVideo2 />
							</AttachmentMedia>
							<AttachmentContent>
								<AttachmentTitle>{block.name}</AttachmentTitle>
								<AttachmentDescription>
									{(
										mime.extension(block.source.media_type) || 'bin'
									).toUpperCase()}
								</AttachmentDescription>
							</AttachmentContent>
						</Attachment>
					);
				default:
					// Unknown files
					return (
						<Attachment>
							<AttachmentMedia variant={'icon'}>
								<FileText />
							</AttachmentMedia>
							<AttachmentContent>
								<AttachmentTitle>{block.name}</AttachmentTitle>
								<AttachmentDescription>
									{(
										mime.extension(block.source.media_type) || 'bin'
									).toUpperCase()}
								</AttachmentDescription>
							</AttachmentContent>
						</Attachment>
					);
			}
		}
		case 'thinking':
			return <ThinkingBlockView block={block} />;
		case 'hint': {
			// Parse source: try JSON, fall back to plain string, default to t('common.message').
			let hintLabel: string;
			let hintSublabel: string | null = null;

			if (block.source) {
				try {
					const parsed = JSON.parse(block.source) as {
						label?: string;
						sublabel?: string;
					};
					// Both halves go through the same i18n table, falling
					// back to the raw text for sources it doesn't cover.
					hintLabel = parsed.label
						? t(`messageBubble.hintSource.${parsed.label.toLowerCase()}`, {
								defaultValue: parsed.label,
							})
						: block.source;
					hintSublabel = parsed.sublabel
						? t(
								`messageBubble.hintSource.${parsed.sublabel.toLowerCase().replace(/\s+/g, '_')}`,
								{ defaultValue: parsed.sublabel },
							)
						: null;
				} catch {
					hintLabel = block.source;
				}
			} else {
				hintLabel = t('common.message');
			}
			const items: (TextBlock | DataBlock)[] =
				typeof block.hint === 'string'
					? [
							{
								type: 'text',
								id: `${block.id}-text`,
								text: block.hint,
								created_at: block.created_at,
							},
						]
					: block.hint;
			return (
				<Collapsible>
					<CollapsibleTrigger asChild>
						<button
							type="button"
							className={cn(
								'group w-full flex gap-2 items-center text-left text-sm text-muted-foreground cursor-pointer hover:text-primary',
							)}
						>
							<span>{hintLabel + (hintSublabel ? ` - ${hintSublabel}` : '')}</span>
							<ChevronRight className="size-3 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
						</button>
					</CollapsibleTrigger>
					<CollapsibleContent className="bg-muted p-2 rounded text-sm">
						{items.map((item, index) => (
							<ASBlock block={item} key={index} />
						))}
					</CollapsibleContent>
				</Collapsible>
			);
		}
		case 'tool_call_group': {
			const { title, insertions, deletions } = summarizeToolGroup(block.calls, t);
			return (
				<Collapsible defaultOpen={false}>
					<CollapsibleTrigger asChild>
						<button
							type="button"
							className={cn(
								'group w-full flex gap-2 items-center text-left text-sm text-muted-foreground cursor-pointer hover:text-primary',
							)}
						>
							<span>{title}</span>
							<ChevronRight className="size-3 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
							<DiffStats insertions={insertions} deletions={deletions} />
						</button>
					</CollapsibleTrigger>
					<CollapsibleContent className="flex flex-col w-full gap-y-1 bg-muted p-2 rounded text-sm text-muted-foreground">
						{block.calls.map((pair) => renderToolCall(pair, t))}
					</CollapsibleContent>
				</Collapsible>
			);
		}

		default:
			// Stored block types without a renderer stay visible as inert raw data.
			return <RawView value={block} />;
	}
}
