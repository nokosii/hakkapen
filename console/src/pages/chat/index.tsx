import { MessageSquareDashed } from 'lucide-react';

import { ChatViewport } from './ChatViewport';
import { Badge } from '@/components/ui/badge';
import {
	Empty,
	EmptyHeader,
	EmptyTitle,
	EmptyDescription,
	EmptyMedia,
} from '@/components/ui/empty';
import {
	Sidebar,
	SidebarContent,
	SidebarGroup,
	SidebarGroupContent,
	SidebarGroupLabel,
	SidebarMenu,
	SidebarMenuButton,
	SidebarMenuItem,
	SidebarProvider,
	useSidebar,
} from '@/components/ui/sidebar';
import { useConsoleState } from '@/console/context';
import { type ConsoleSession, sessionsForUser } from '@/console/model';
import { OwnerSelect } from '@/console/OwnerSelect';
import { pending, SnapshotNotice } from '@/console/SnapshotNotice';
import { formatActivity, isTodayInTaiwan, text } from '@/console/text';
import { useTranslation } from '@/i18n/useI18n.ts';
import { cn } from '@/lib/utils';

/**
 * The chat page's outer shell. Responsibilities split cleanly:
 *
 * - **This component** owns *which* user and session is being viewed. The
 *   selection lives in the console state, in memory only: nothing is
 *   written to the URL or to browser storage. Renders the main left
 *   sidebar (user picker + session list) and feeds the chat viewport.
 * - **`ChatViewport`** owns *what* to render for the open session.
 *
 * Everything here is a read of stored data: there is no create, rename or
 * delete, and nothing is selected on the reader's behalf.
 *
 * @returns The chat page JSX.
 */
const ChatPageInner = () => {
	const { t } = useTranslation();
	const state = useConsoleState();
	const { conversation } = state;
	const sessions = sessionsForUser(state.list.data.items, state.userId);

	const { isMobile, open, setOpenMobile } = useSidebar();

	const openSessionId = conversation?.sessionId ?? null;

	// Grouped by the day in Taiwan, the zone every time here is shown in.
	const todaySessions = sessions.filter((sess) => isTodayInTaiwan(sess.activity_at));
	const earlierSessions = sessions.filter((sess) => !todaySessions.includes(sess));

	const renderSession = (session: ConsoleSession) => {
		return (
			<SidebarMenuItem key={session.session_id}>
				<SidebarMenuButton
					size="lg"
					className="h-auto text-muted-foreground hover:text-foreground"
					isActive={openSessionId === session.session_id}
					aria-current={openSessionId === session.session_id ? 'true' : undefined}
					onClick={() => {
						state.select(session.session_id);
						setOpenMobile(false);
					}}
				>
					{/* The menu button truncates its last child; the lines inside wrap instead,
					    so no font width can cut them off. */}
					<span className="min-w-0 flex-1">
						<span className="flex min-w-0 flex-col whitespace-pre-wrap">
							<span className="flex min-w-0 items-center gap-x-1.5">
								<span className="min-w-0 break-words">{session.title || text.untitled}</span>
								{session.deleted && (
									<Badge variant="destructive" className="shrink-0">
										{text.deleted}
									</Badge>
								)}
							</span>
							<span className="break-all text-xs text-text-tertiary font-mono">
								{text.owner(session.user_id)} · {text.messages(session.message_count)}
							</span>
							<time
								className="break-words text-xs text-text-tertiary font-mono"
								dateTime={session.activity_at}
							>
								{formatActivity(session.activity_at)}
							</time>
							{session.deleted_at && (
								<time
									className="break-words text-xs text-text-tertiary font-mono"
									dateTime={session.deleted_at}
								>
									{text.deletedAt(formatActivity(session.deleted_at))}
								</time>
							)}
						</span>
					</span>
				</SidebarMenuButton>
			</SidebarMenuItem>
		);
	};

	return (
		<div className="flex h-full w-full p-2 gap-2">
			{/*
			 * Desktop stays `collapsible="none"` so the session list sits in
			 * normal flow beside the app rail (AppSidebar). Mobile switches to
			 * `offcanvas`, which makes shadcn's Sidebar render its Sheet overlay
			 * (the drawer we want) — instead of the desktop `fixed left-0`
			 * container, which would otherwise cover the app rail.
			 *
			 * On desktop a collapsed list is hidden, not unmounted: the
			 * viewport's trigger brings it back, and the open session stays
			 * selected meanwhile.
			 */}
			<Sidebar
				collapsible={isMobile ? 'offcanvas' : 'none'}
				className={cn('rounded-[22px]', !isMobile && !open && 'hidden')}
			>
				{/* Scrolling moves down to the session list below, so the
				    owner and agent pickers stay put. */}
				<SidebarContent className="my-2 overflow-hidden">
					<SidebarGroup className="px-2 py-0">
						<SidebarGroupLabel className="justify-between">
							{text.ownerGroup}
						</SidebarGroupLabel>
						<SidebarGroupContent className="flex items-center">
							<OwnerSelect />
						</SidebarGroupContent>
						<span className="px-2 text-xs text-muted-foreground">{text.readOnly}</span>
					</SidebarGroup>
					<SidebarGroup className="mt-5 min-h-0 flex-1 px-2 py-0">
						<SidebarGroupLabel className="justify-between">
							{t('chat.session.label')}
							<span className="text-[10px] text-text-data font-mono">
								{sessions.length}
							</span>
						</SidebarGroupLabel>
						<span className="px-2 mb-2 text-xs text-muted-foreground">
							{text.activityNote}
						</span>
						<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
							<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
								{pending(state.list, state.list.data.items.length > 0) ? (
									<SnapshotNotice resource={state.list} onRetry={state.refresh} />
								) : sessions.length === 0 ? (
									<Empty className="border-none py-4 min-h-50">
										<EmptyHeader>
											<EmptyMedia variant="icon">
												<MessageSquareDashed />
											</EmptyMedia>
											<EmptyTitle>{t('chat.session.emptyTitle')}</EmptyTitle>
											<EmptyDescription>{text.emptyList}</EmptyDescription>
										</EmptyHeader>
									</Empty>
								) : (
									<>
										{todaySessions.length > 0 && (
											<SidebarGroup>
												<SidebarGroupLabel>
													{t('chat.session.today')}
												</SidebarGroupLabel>
												<SidebarGroupContent>
													<SidebarMenu>
														{todaySessions.map(renderSession)}
													</SidebarMenu>
												</SidebarGroupContent>
											</SidebarGroup>
										)}
										{earlierSessions.length > 0 && (
											<SidebarGroup>
												<SidebarGroupLabel>
													{t('chat.session.earlier')}
												</SidebarGroupLabel>
												<SidebarGroupContent>
													<SidebarMenu>
														{earlierSessions.map(renderSession)}
													</SidebarMenu>
												</SidebarGroupContent>
											</SidebarGroup>
										)}
										{state.list.data.has_more && (
											<span className="px-2 text-xs text-muted-foreground">{text.moreSessions}</span>
										)}
									</>
								)}
							</div>
						</SidebarGroupContent>
					</SidebarGroup>
				</SidebarContent>
			</Sidebar>
			<div className="flex flex-1 min-w-0">
				<ChatViewport sessionId={openSessionId} />
			</div>
		</div>
	);
};

// Whether the session list is open lives in the console state, in memory
// only, so it survives a visit to another page and resets on reload.
export const ChatPage = () => {
	const { listOpen, setListOpen } = useConsoleState();
	return (
		<SidebarProvider open={listOpen} onOpenChange={setListOpen}>
			<ChatPageInner />
		</SidebarProvider>
	);
};
