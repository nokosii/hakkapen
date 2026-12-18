import type { ReactNode } from 'react';

import { errorText, text } from './text';
import type { Resource } from './useConsole';
import { Button } from '@/components/ui/button';

/**
 * Loading and failure wording for one stored snapshot. Renders nothing once
 * the snapshot is ready, so callers show their own data or empty state.
 */
export function SnapshotNotice({ resource, onRetry }: { resource: Resource<unknown>; onRetry?: () => void }): ReactNode {
	if (resource.status === 'error' && resource.error) {
		return (
			<div role="alert" className="flex flex-col gap-2 p-2 text-sm text-muted-foreground">
				{errorText(resource.error)}
				{onRetry && (
					<Button variant="outline" size="sm" onClick={onRetry}>
						{text.retry}
					</Button>
				)}
			</div>
		);
	}
	if (resource.status === 'loading' || resource.status === 'idle') {
		return (
			<div role="status" className="p-2 text-sm text-muted-foreground">
				{text.loading}
			</div>
		);
	}
	return null;
}

/** True while a snapshot has nothing ready to show. */
export function pending(resource: Resource<unknown>, hasData: boolean): boolean {
	return resource.status === 'error' || (resource.status !== 'ready' && !hasData);
}
