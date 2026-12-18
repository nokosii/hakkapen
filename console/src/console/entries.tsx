import { Info, MessageSquareDashed } from 'lucide-react';
import { type FocusEvent, type KeyboardEvent, type ReactNode, useId, useReducer, useRef } from 'react';

import { useConsoleState } from './context';
import { failurePairs, type Item, messageStatus, usageRows } from './debug';
import { DETAILS_CLOSED, detailsOpen, detailsStep } from './details';
import { ErrorBoundary } from './ErrorBoundary';
import { Facts, RawData, RawView, Stored } from './Facts';
import type { HistoryEntry } from './history';
import { text } from './text';
import { ASMessageBubble } from '@/components/chat/ASMessageBubble';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia } from '@/components/ui/empty';
import { cn } from '@/lib/utils';

/** The stored JSON of a debug history item; older shapes without it are their own record. */
const rawOf = (value: unknown): unknown =>
	typeof value === 'object' && value !== null && 'raw_json' in value ? (value as Item).raw_json : value;

/** A stored item the official renderer cannot take, kept visible as its raw data. */
function RawRecord({ value }: { value: unknown }) {
	const error = typeof value === 'object' && value !== null ? (value as Item).presentation_error : undefined;
	return (
		<div className="flex flex-col gap-1 text-xs text-muted-foreground">
			{text.renderFailed}
			{typeof error === 'string' && <span>{text.presentationError(error)}</span>}
			<RawView value={rawOf(value)} />
		</div>
	);
}

/**
 * The stored facts of one message, framed apart from its body: the usage that
 * has something to count, status and times, every stored error or
 * interruption beside what the user was shown, and the raw data.
 */
function DetailFacts({ item, id }: { item: Item; id: string }) {
	const usage = usageRows(item);
	const pairs = failurePairs(item);
	return (
		<div id={id} role="group" aria-label={text.details.label} className="flex w-full flex-col gap-y-1.5 rounded-md border px-2 py-1.5 text-xs">
			<div className="flex flex-row flex-wrap gap-x-4 gap-y-1">
				{usage.length > 0 && (
					<div className="flex flex-col gap-y-0.5">
						<span className="text-muted-foreground">{text.details.usage}</span>
						<Facts rows={usage} />
					</div>
				)}
				<div className="flex flex-col gap-y-0.5">
					<span className="text-muted-foreground">{text.details.status}</span>
					<Facts rows={messageStatus(item)} />
				</div>
			</div>
			{pairs.map((pair, index) => (
				<div key={index} className="flex flex-col gap-y-0.5">
					<span className="text-muted-foreground">{pair.label}</span>
					<span className="text-muted-foreground">{text.failure.original}</span>
					<Stored>{pair.original}</Stored>
					<Stored>{text.failure.display(pair.display)}</Stored>
				</div>
			))}
			<RawData value={rawOf(item)} />
		</div>
	);
}

/**
 * The info icon under one message and the details it opens. Resting the
 * pointer on the icon or reaching it with the keyboard shows them; a click,
 * tap or Enter keeps them open until the next one, and Escape closes them and
 * puts focus back on the icon. Hovering alone never moves focus. With 顯示所有
 * 詳情 on, every message, including ones loaded later, shows the same block.
 */
export function MessageDetails({ item, end = false }: { item: Item; end?: boolean }) {
	const { allDetails } = useConsoleState();
	const [state, send] = useReducer(detailsStep, DETAILS_CLOSED);
	const icon = useRef<HTMLButtonElement>(null);
	const id = useId();
	const open = allDetails || detailsOpen(state);

	// Focus arriving from outside: on the icon only the keyboard peeks (a click pins instead).
	const onFocus = (event: FocusEvent<HTMLDivElement>) => {
		if (event.currentTarget.contains(event.relatedTarget)) return;
		const target: Element = event.target;
		if (target !== icon.current || target.matches(':focus-visible')) send('focus');
	};
	const onBlur = (event: FocusEvent<HTMLDivElement>) => {
		if (!event.currentTarget.contains(event.relatedTarget)) send('blur');
	};
	const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
		if (event.key !== 'Escape' || !detailsOpen(state)) return;
		send('dismiss');
		icon.current?.focus();
	};

	return (
		<div
			className="flex flex-col gap-y-1 px-2"
			onPointerLeave={() => send('leave')}
			onFocus={onFocus}
			onBlur={onBlur}
			onKeyDown={onKeyDown}
		>
			<Button
				ref={icon}
				variant="ghost"
				size="icon-xs"
				className={cn('text-muted-foreground', end && 'self-end')}
				aria-label={text.details.label}
				aria-expanded={open}
				aria-controls={open ? id : undefined}
				onPointerEnter={(event) => {
					if (event.pointerType === 'mouse') send('enter');
				}}
				onClick={() => {
					// While every message shows its details the icon has nothing to switch: no hidden pin is left behind.
					if (!allDetails) send('toggle');
				}}
			>
				<Info />
			</Button>
			{open && <DetailFacts item={item} id={id} />}
		</div>
	);
}

/** One stored history item: the official bubble, or the raw record when it cannot be rendered. */
export function Entry({ entry }: { entry: HistoryEntry }) {
	if (entry.kind === 'record') return <RawRecord value={entry.value} />;
	const item = entry.message as unknown as Item;
	return (
		<div className="flex flex-col gap-y-1.5">
			<ErrorBoundary fallback={<RawRecord value={item} />}>
				<ASMessageBubble message={entry.message} />
			</ErrorBoundary>
			<ErrorBoundary fallback={<RawRecord value={item} />}>
				<MessageDetails item={item} end={entry.message.role === 'user'} />
			</ErrorBoundary>
		</div>
	);
}

export function Notice({ children, alert = false }: { children: ReactNode; alert?: boolean }) {
	return (
		<Empty className="border-none">
			<EmptyHeader>
				<EmptyMedia variant="icon">
					<MessageSquareDashed />
				</EmptyMedia>
				<EmptyDescription role={alert ? 'alert' : 'status'}>{children}</EmptyDescription>
			</EmptyHeader>
		</Empty>
	);
}
