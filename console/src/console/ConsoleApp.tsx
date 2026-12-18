import './suppress-global-errors';
import { MessageSquareDashed, ShieldAlert } from 'lucide-react';

import { ConsoleContext } from './context';
import { ErrorBoundary } from './ErrorBoundary';
import { errorText, text } from './text';
import { type Phase, useConsole } from './useConsole';
import { AppLayout } from '@/components/layout/AppLayout';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { ChatPage } from '@/pages/chat';

/** Full-page notice for every state in which no conversation data is shown. */
function StatusScreen({ phase, onRetry }: { phase: Exclude<Phase, 'ready'>; onRetry: () => void }) {
	const message = phase === 'checking' ? text.checking : errorText(phase);
	return (
		<div className="flex h-svh w-full items-center justify-center p-4">
			<Empty>
				<EmptyHeader>
					<EmptyMedia variant="icon">{phase === 'forbidden' ? <ShieldAlert /> : <MessageSquareDashed />}</EmptyMedia>
					<EmptyTitle>{text.title}</EmptyTitle>
					<EmptyDescription role={phase === 'checking' ? 'status' : 'alert'}>{message}</EmptyDescription>
				</EmptyHeader>
				{phase !== 'checking' && (
					<Button variant="outline" size="sm" onClick={onRetry}>
						{text.retry}
					</Button>
				)}
			</Empty>
		</div>
	);
}

function ConsoleShell() {
	const state = useConsole();
	if (state.phase !== 'ready') return <StatusScreen phase={state.phase} onRetry={state.start} />;
	return (
		<ConsoleContext.Provider value={state}>
			<AppLayout>
				{/* A page that fails to render leaves the icon rail usable. */}
				<ErrorBoundary fallback={<div className="p-4 text-sm text-muted-foreground" role="alert">{text.appFailed}</div>}>
					<ChatPage />
				</ErrorBoundary>
			</AppLayout>
		</ConsoleContext.Provider>
	);
}

export default function ConsoleApp() {
	return (
		<ErrorBoundary fallback={<div className="p-4 text-sm text-muted-foreground" role="alert">{text.appFailed}</div>}>
			<ConsoleShell />
		</ErrorBoundary>
	);
}
