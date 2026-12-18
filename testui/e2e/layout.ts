/** Layout bounds every screenshot of the test front end is checked against. */
import type { Page } from '@playwright/test';

/**
 * What a user would call broken at a glance: horizontal scroll, text under 16px, a control under 44×44px,
 * text cut off sideways inside its box.
 */
export async function layoutProblems(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const problems: string[] = [];
		const root = document.documentElement;
		if (root.scrollWidth > root.clientWidth + 1) problems.push(`horizontal scroll ${root.scrollWidth}>${root.clientWidth}`);
		const visible = (el: Element) => {
			const box = el.getBoundingClientRect();
			const style = getComputedStyle(el);
			return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth;
		};
		for (const el of document.querySelectorAll('button, input, textarea, summary, a[href]')) {
			if (!visible(el) || el.closest('.sr-only')) continue;
			const box = el.getBoundingClientRect();
			if (box.width < 43.5 || box.height < 43.5) problems.push(`small control ${el.tagName} "${(el.textContent ?? '').trim().slice(0, 20)}" ${Math.round(box.width)}x${Math.round(box.height)}`);
		}
		const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
		for (let node = walker.nextNode(); node; node = walker.nextNode()) {
			const el = node.parentElement;
			if (!el || !node.textContent?.trim() || !visible(el) || el.closest('.sr-only')) continue;
			const size = parseFloat(getComputedStyle(el).fontSize);
			if (size < 16) problems.push(`small text ${size}px "${node.textContent.trim().slice(0, 20)}"`);
			// Text cut off sideways inside its box (ellipsis or hidden overflow).
			if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX === 'hidden') problems.push(`clipped text "${node.textContent.trim().slice(0, 20)}"`);
		}
		return [...new Set(problems)];
	});
}
