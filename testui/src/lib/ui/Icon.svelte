<script lang="ts">
	/** Small inline icons (24px grid, stroke). */
	let { name, size = 20 }: { name: string; size?: number } = $props();
	const PATHS: Record<string, string> = {
		menu: 'M4 6h16M4 12h16M4 18h16',
		plus: 'M12 5v14M5 12h14',
		send: 'M4 12l16-8-6 16-2-7-8-1z',
		stop: 'M7 7h10v10H7z',
		trash: 'M5 7h14M10 11v6M14 11v6M7 7l1 12h8l1-12M9 7V4h6v3',
		up: 'M12 19V5M5 12l7-7 7 7',
		download: 'M12 3v12M7 10l5 5 5-5M5 16v5h14v-5',
		globe: 'M21 12a9 9 0 11-18 0 9 9 0 0118 0M3 12h18M12 3c5 5 5 13 0 18-5-5-5-13 0-18',
		check: 'M5 12l5 5 9-10',
		alert: 'M12 4l9 16H3zM12 10v4M12 17v.5',
		info: 'M12 8v.5M12 11v6M12 3a9 9 0 100 18 9 9 0 000-18z',
		search: 'M10.5 3a7.5 7.5 0 100 15 7.5 7.5 0 000-15zM16 16l5 5',
		plug: 'M9 3v5M15 3v5M7 8h10v4a5 5 0 01-10 0zM12 17v4',
		wifi: 'M4 9a12 12 0 0116 0M7 12.5a8 8 0 0110 0M10 16a3 3 0 014 0M12 19.5v.5',
		user: 'M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0',
		close: 'M6 6l12 12M18 6L6 18',
		shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4',
		tool: 'M14 6a4 4 0 00-5 5l-6 6 3 3 6-6a4 4 0 005-5l-3 3-3-3z',
		clock: 'M12 7v5l3 2M12 3a9 9 0 100 18 9 9 0 000-18z',
		mic: 'M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3',
		'mic-off': 'M4 4l16 16M9 9v3a3 3 0 005 2.2M15 10V6a3 3 0 00-5.8-1M5 11a7 7 0 0011.5 5.4M19 11a7 7 0 01-.6 2.8M12 18v3',
		wave: 'M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4',
		volume: 'M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 010 6M18.5 6.5a8 8 0 010 11',
		hand: 'M8 13V5.5a1.5 1.5 0 013 0V11M11 10V4.5a1.5 1.5 0 013 0V11M14 10.5V6a1.5 1.5 0 013 0v7a7 7 0 01-7 7 6 6 0 01-5.2-3L3 13.6a1.5 1.5 0 012.5-1.6L8 15',
		'phone-off': 'M3 3l18 18M10.7 13.3A13 13 0 018 10l2-2-3-5H4a1 1 0 00-1 1 17 17 0 004.9 11.1M13 16l1-1 5 3v3a1 1 0 01-1 1 17 17 0 01-7.6-2.7'
	};
</script>

<svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
	<path d={PATHS[name] ?? ''} />
</svg>
