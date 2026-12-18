import { Check, ChevronDown } from 'lucide-react';

import { useConsoleState } from './context';
import { usersOf } from './model';
import { text } from './text';
import { Button } from '@/components/ui/button';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

/**
 * Which user's sessions the list shows. The first entry is every user: the
 * cross-user list by latest stored activity. Users come from the list itself.
 */
export function OwnerSelect() {
	const { list, userId, selectUser } = useConsoleState();
	const label = userId === null ? text.allOwners : text.owner(userId);

	const item = (id: string | null, name: string) => (
		<DropdownMenuItem key={id ?? ''} onSelect={() => selectUser(id)}>
			{id === userId ? <Check className="size-3.5 shrink-0" /> : <span className="size-3.5 shrink-0" />}
			<span className="min-w-0 flex-1 break-all">{name}</span>
		</DropdownMenuItem>
	);

	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="ghost" className="flex-1 min-w-0 justify-between gap-1 font-normal" aria-label={text.ownerSelect}>
					<span className="min-w-0 break-all">{label}</span>
					<ChevronDown className="size-3.5 text-muted-foreground" />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="start" className="min-w-56 max-h-72 overflow-y-auto">
				{item(null, text.allOwners)}
				<DropdownMenuSeparator />
				{usersOf(list.data.items).map((id) => item(id, text.owner(id)))}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}
