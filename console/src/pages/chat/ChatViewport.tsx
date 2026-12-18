import { Info, RefreshCw } from 'lucide-react';

import { ChatContent } from '@/components/chat/ChatContent.tsx';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
	ResizablePanel,
	ResizablePanelGroup,
} from '@/components/ui/resizable.tsx';
import { SidebarTrigger, useSidebar } from '@/components/ui/sidebar';
import { useConsoleState } from '@/console/context';
import { formatActivity, text } from '@/console/text';
import { useIsMobile } from '@/hooks/use-mobile';

interface ChatViewportProps {
	/** The session whose stored messages are rendered here. */
	sessionId: string | null;
}

/**
 * The right-hand main panel of the chat page: the open session's name,
 * owner and deleted mark, and its stored messages with every tool call.
 *
 * Read-only by design. Everything shown is the last successful read of
 * stored data: nothing is written back and nothing subscribes to a live run.
 *
 * @param sessionId - The session to show. `null` while no session is
 *   selected yet.
 * @returns The right-side main JSX of the chat page.
 */
export function ChatViewport({ sessionId }: ChatViewportProps) {
	const isMobile = useIsMobile();
	const { open: listOpen } = useSidebar();
	const state = useConsoleState();
	const { conversation } = state;
	const detail = conversation?.detail.data ?? null;
	const listed = state.list.data.items.find((v) => v.session_id === sessionId) ?? null;

	// Everything below is what the server stored; a missing value is simply not shown.
	const summary = detail ?? listed;
	const name = summary?.title ?? '';
	const title = sessionId
		? [name || text.untitled, summary ? text.owner(summary.user_id) : null].filter(Boolean).join(' · ')
		: text.title;
	const deletedAt = summary?.deleted_at ?? null;
	const deleted = summary?.deleted ?? false;

	return (
		<>
			<main className="flex size-full">
				<ResizablePanelGroup orientation="horizontal">
					<ResizablePanel
						className="flex flex-1 rounded-[22px] bg-card shadow-panel"
						// A phone is narrower than the desktop minimum: there the
						// conversation takes the width it is given instead of
						// being pushed past the screen edge.
						minSize={isMobile ? undefined : '24rem'}
					>
						<div className="flex flex-col flex-1 min-h-0 min-w-0 overflow-x-hidden p-2">
							<div className="flex flex-row gap-x-2 justify-between">
								<div className="flex min-w-0 flex-row items-center gap-x-1">
									{/* On a phone this opens the list drawer; on desktop
									    it collapses and brings back the list beside. */}
									<SidebarTrigger
										aria-label={isMobile ? text.openList : listOpen ? text.collapseList : text.expandList}
										aria-expanded={isMobile ? undefined : listOpen}
									/>
									{/* The open session, named opposite its own
									    settings. The sidebar is the only other
									    place the name appears, and it collapses
									    on mobile — so on a narrow screen this is
									    the only thing saying which conversation
									    is on screen. */}
									<span
										className="min-w-0 break-words px-2 text-sm text-muted-foreground"
										title={title}
									>
										{title}
									</span>
									{deleted && (
										<Badge variant="destructive" className="shrink-0">
											{deletedAt ? (
												<time dateTime={deletedAt}>
													{text.deletedAt(formatActivity(deletedAt))}
												</time>
											) : (
												text.deleted
											)}
										</Badge>
									)}
								</div>
								{/* Never squeezed by a long session name: the
								    name wraps instead. */}
								<div className="flex shrink-0 flex-row items-center gap-x-1">
									{/* Applies to every loaded message and to the
									    pages loaded later; off again after a reload. */}
									<Button
										variant={state.allDetails ? 'secondary' : 'ghost'}
										size="sm"
										aria-pressed={state.allDetails}
										aria-label={text.details.showAll}
										onClick={() => state.setAllDetails(!state.allDetails)}
									>
										<Info />
										<span className="max-md:hidden">{text.details.showAll}</span>
									</Button>
									<Button variant="ghost" size="sm" aria-label={text.refresh} onClick={state.refresh}>
										<RefreshCw />
										<span className="max-md:hidden">{text.refresh}</span>
									</Button>
								</div>
							</div>
							<div className="flex flex-1 justify-center min-h-0 overflow-hidden relative [--chat-content-w:48rem]">
								<ChatContent
									className={'max-w-[var(--chat-content-w)] w-full'}
									conversation={conversation}
									onLoadOlder={state.loadOlder}
									onRetry={state.select}
								/>
							</div>
						</div>
					</ResizablePanel>
				</ResizablePanelGroup>
			</main>
		</>
	);
}
