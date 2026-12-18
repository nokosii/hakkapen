import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import './index.css';
import './i18n';
import App from './console/ConsoleApp.tsx';
import { TooltipProvider } from '@/components/ui/tooltip.tsx';

// Render failures are contained by the console's own boundaries; React must
// not forward them (and any stored content in their messages) to the console.
const ignore = () => {};
createRoot(document.getElementById('root')!, {
	onCaughtError: ignore,
	onUncaughtError: ignore,
	onRecoverableError: ignore,
}).render(
	<StrictMode>
		<TooltipProvider>
			<App />
		</TooltipProvider>
	</StrictMode>,
);
