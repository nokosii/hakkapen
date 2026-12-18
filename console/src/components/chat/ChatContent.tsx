import { ReplyFinishedReason } from '@agentscope-ai/agentscope/event';
import { TriangleAlert } from 'lucide-react';
import React, { useLayoutEffect, useRef } from 'react';

import { Button } from '../ui/button';
import { Alert, AlertTitle } from '@/components/ui/alert.tsx';
import { Marker, MarkerContent } from '@/components/ui/marker';
import { Entry, Notice } from '@/console/entries';
import { errorText, text } from '@/console/text';
import type { ConversationState } from '@/console/useConsole';
import { useTranslation } from '@/i18n/useI18n';
import { cn } from '@/lib/utils';

/**
 * A gap this long between two messages gets a marker stamping when the
 * conversation resumed — long enough that it *was* resumed, rather than
 * merely paused to read the last reply.
 */
const TIME_MARKER_GAP_MS = 10 * 60 * 1000;

/**
 * Stamp for a resumed conversation. The time alone is enough while the
 * marker and the message above it share a day; once the gap crosses
 * midnight the date has to come with it. Both come from `Intl`, so
 * "Aug 13, 13:03" and "8月13日 13:03" fall out of the active language
 * rather than out of a hand-written pattern per locale.
 */
function markerStamp(at: Date, previous: Date, language: string): string {
	const sameDay = at.toDateString() === previous.toDateString();
	return new Intl.DateTimeFormat(language, {
		...(sameDay ? {} : { month: 'short', day: 'numeric' }),
		hour: '2-digit',
		minute: '2-digit',
		hour12: false,
	}).format(at);
}

interface ChatContentProps {
	/** The open conversation's stored history, or `null` when none is selected. */
	conversation: ConversationState | null;
	/** Reads the next older stored page. */
	onLoadOlder: () => void;
	/** Reads the conversation again after a failed read. */
	onRetry: (sessionId: string) => void;
	className?: string;
}

const ChatContentComponent: React.FC<ChatContentProps> = ({
	conversation,
	onLoadOlder,
	onRetry,
	className,
}) => {
	const { t, i18n } = useTranslation();
	const scroller = useRef<HTMLDivElement>(null);
	const anchor = useRef<{ height: number; top: number } | null>(null);

	// A fresh latest page starts at the newest message.
	useLayoutEffect(() => {
		const element = scroller.current;
		if (element) element.scrollTop = element.scrollHeight;
	}, [conversation?.sessionId, conversation?.resetCount]);

	// An older page keeps the reader on the message they were looking at.
	useLayoutEffect(() => {
		const element = scroller.current;
		if (element && anchor.current) {
			element.scrollTop = anchor.current.top + (element.scrollHeight - anchor.current.height);
			anchor.current = null;
		}
	}, [conversation?.prependCount]);

	const entries = conversation?.entries ?? [];
	const ready = conversation?.status === 'ready';
	// Anything but a loaded history with messages in it shows a centred
	// notice: nothing selected, still loading, a failed read, or no messages.
	const isEmpty = !ready || entries.length === 0;

	const loadOlder = () => {
		const element = scroller.current;
		if (element) anchor.current = { height: element.scrollHeight, top: element.scrollTop };
		onLoadOlder();
	};

	const last = entries[entries.length - 1];

	return (
		<div
			className={cn(
				'flex flex-col h-full w-full items-center gap-4',
				isEmpty && 'justify-center',
				className,
			)}
		>
			{!conversation ? (
				<Notice>{text.pickConversation}</Notice>
			) : conversation.status === 'loading' ? (
				<Notice>{text.loading}</Notice>
			) : conversation.status === 'error' && conversation.error ? (
				<div className="flex flex-col items-center gap-2 p-4">
					<Notice alert>{errorText(conversation.error)}</Notice>
					<Button variant="outline" size="sm" onClick={() => onRetry(conversation.sessionId)}>
						{text.retry}
					</Button>
				</div>
			) : isEmpty ? (
				<Notice>{text.emptyConversation}</Notice>
			) : (
				<div ref={scroller} className="min-h-0 w-full flex-1 overflow-y-auto overscroll-contain">
					<div className="flex min-h-full flex-col gap-6 p-4">
						{conversation.hasMore && (
							<div className="flex flex-col items-center gap-2">
								<Button
									variant="outline"
									size="sm"
									disabled={conversation.older === 'loading'}
									onClick={loadOlder}
								>
									{conversation.older === 'loading' ? text.loadingOlder : text.loadOlder}
								</Button>
								{conversation.older === 'error' && conversation.olderError && (
									<span role="alert" className="text-xs text-muted-foreground">
										{errorText(conversation.olderError)}
									</span>
								)}
							</div>
						)}
						{entries.map((entry, index) => {
							const previous = entries[index - 1];
							const at = entry.kind === 'message' ? new Date(entry.message.created_at) : null;
							const previousAt =
								at && previous?.kind === 'message'
									? new Date(previous.message.finished_at ?? previous.message.created_at)
									: at;
							return (
								<div key={entry.key} className="min-w-0 shrink-0">
									{at &&
										previousAt &&
										at.getTime() - previousAt.getTime() > TIME_MARKER_GAP_MS && (
											<Marker
												variant="separator"
												className="mb-6 font-mono text-xs"
											>
												<MarkerContent>
													{markerStamp(at, previousAt, i18n.language)}
												</MarkerContent>
											</Marker>
										)}
									<Entry entry={entry} />
								</div>
							);
						})}
						{last?.kind === 'message' &&
							last.message.finished_reason === ReplyFinishedReason.EXCEED_MAX_ITERS && (
								<Alert
									variant={'default'}
									className="border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-50"
								>
									<TriangleAlert />
									<AlertTitle>{t('chat.maxItersExceeded.title')}</AlertTitle>
								</Alert>
							)}
					</div>
				</div>
			)}
		</div>
	);
};

export const ChatContent = React.memo(ChatContentComponent);
