import path from 'path';

import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import svgr from 'vite-plugin-svgr';
import { defineConfig } from 'vitest/config';

// Standalone document served by the hakkaGPT console server under /console/ (relative paths).
export default defineConfig({
	base: './',
	// The console uses no Vite env files, and unit tests must read no .env* file.
	envDir: false,
	plugins: [react(), tailwindcss(), svgr()],
	server: {
		proxy: {
			// The page reads relative 'api/...'; in development that is /api, served by the console server under /console/api.
			'/api': { target: process.env.CONSOLE_API_ORIGIN ?? 'http://127.0.0.1:8050', rewrite: (p) => '/console' + p },
		},
	},
	resolve: {
		alias: {
			'@': path.resolve(__dirname, './src'),
		},
	},
	build: {
		outDir: 'build',
		emptyOutDir: true,
	},
	test: {
		include: ['tests/unit/**/*.test.ts'],
		environment: 'node',
	},
});
