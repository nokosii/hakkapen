import { ChevronRight, Copy } from 'lucide-react';
import { type ReactNode, useMemo, useState } from 'react';

import { fact, isRecord, type Row } from './debug';
import { rawText } from './raw';
import { text } from './text';
import { Button } from '@/components/ui/button';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { copyToClipboard } from '@/utils/common';

/** Labelled stored values, one per line; values are plain text nodes. */
export function Facts({ rows }: { rows: Row[] }) {
	return (
		<div className="flex flex-col gap-y-0.5 text-xs">
			{rows.map((row) => (
				<div key={row.label} className="flex flex-row gap-x-2">
					<span className="shrink-0 text-muted-foreground">{row.label}</span>
					<span className="min-w-0 break-all font-mono">{row.value}</span>
				</div>
			))}
		</div>
	);
}

/** Stored free text or raw data, verbatim and inert. */
export function Stored({ children }: { children: string }) {
	return <pre className="border rounded-sm bg-background p-2 text-xs overflow-auto whitespace-pre-wrap">{children}</pre>;
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
	return (
		<section className="flex flex-col gap-y-1.5">
			<span className="text-sm font-medium">{title}</span>
			{children}
		</section>
	);
}

/** A closed disclosure over stored content that is already loaded; opening it reads nothing. */
export function Disclosure({ label, children }: { label: string; children: ReactNode }) {
	return (
		<Collapsible>
			<CollapsibleTrigger asChild>
				<button type="button" className="flex items-center gap-2 text-left text-xs text-muted-foreground cursor-pointer hover:text-primary">
					<span>{label}</span>
					<ChevronRight className="size-3 shrink-0" />
				</button>
			</CollapsibleTrigger>
			<CollapsibleContent className="flex flex-col gap-y-1.5">{children}</CollapsibleContent>
		</Collapsible>
	);
}

/**
 * One stored value as raw data: YAML to read and 複製 JSON for the same value
 * as JSON. Every raw-data view of the console is this one, so the conversion,
 * the copy and their failure notes follow a single rule.
 */
export function RawView({ value }: { value: unknown }) {
	const raw = useMemo(() => rawText(value), [value]);
	// The result of the last copy, kept with the value it copied: a refreshed value starts without a message.
	const [copied, setCopied] = useState<{ of: unknown; ok: boolean } | null>(null);
	const json = raw.json;
	const result = copied && copied.of === value ? copied.ok : null;
	return (
		<div className="flex flex-col gap-y-1.5">
			{raw.note && <span role="note" className="text-xs text-muted-foreground">{raw.note}</span>}
			<Stored>{raw.text}</Stored>
			{json !== null && (
				<div className="flex flex-row flex-wrap items-center gap-2">
					<Button variant="outline" size="xs" onClick={() => void copyToClipboard(json).then((ok) => setCopied({ of: value, ok }))}>
						<Copy />
						{text.raw.copy}
					</Button>
					<span role="status" className="text-xs text-muted-foreground">
						{result === null ? null : result ? text.raw.copied : text.raw.copyFailed}
					</span>
				</div>
			)}
		</div>
	);
}

/**
 * One stored value in a debug block: an object or a list is raw data (YAML
 * with the JSON copy); text and other scalars stay as they are stored.
 * `scalar` words what a missing or empty value reads as in that block.
 */
export function StoredValue({ value, scalar = fact }: { value: unknown; scalar?: (value: unknown) => string }) {
	return isRecord(value) || Array.isArray(value) ? <RawView value={value} /> : <Stored>{scalar(value)}</Stored>;
}

/** The raw data of one stored record, behind its own toggle. */
export function RawData({ value, label = text.rawData }: { value: unknown; label?: string }) {
	return (
		<Disclosure label={label}>
			<RawView value={value} />
		</Disclosure>
	);
}
