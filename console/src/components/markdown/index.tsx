import * as React from 'react';
import { defaultRehypePlugins, Streamdown, type UrlTransform } from 'streamdown';

import { cn } from '@/lib/utils';

type Pluggable = NonNullable<React.ComponentProps<typeof Streamdown>['rehypePlugins']>[number];

// Stored history is untrusted. No raw HTML (rehype-raw is left out and HTML is
// skipped), no media: images become a static "blocked" hint, and only http/https
// links survive. Mermaid, math and highlighting stay plain text (no plugins).
const [harden] = defaultRehypePlugins.harden as [Pluggable, unknown];
const SAFE_REHYPE_PLUGINS = [
	defaultRehypePlugins.sanitize,
	[harden, { allowedLinkPrefixes: ['*'], allowedImagePrefixes: [], allowDataImages: false }],
] as Pluggable[];
const httpLinksOnly: UrlTransform = (url, key) =>
	key === 'href' && /^https?:\/\//i.test(url) ? url : null;

function Markdown({ className, ...props }: React.ComponentProps<typeof Streamdown>) {
	return (
		<Streamdown
			data-slot="markdown"
			className={cn('cn-markdown w-full min-w-0 overflow-hidden', className)}
			{...props}
			plugins={{}}
			controls={false}
			skipHtml
			rehypePlugins={SAFE_REHYPE_PLUGINS}
			urlTransform={httpLinksOnly}
			linkSafety={{ enabled: false }}
			parseIncompleteMarkdown={false}
		/>
	);
}

export { Markdown };
