/**
 * Log in to the protected test site (#19) once with password + TOTP and keep the cookie for the acceptance
 * run (site.config.ts). TESTUI_LOGIN_PASSWORD and TESTUI_LOGIN_TOTP_SECRET come from the Bitwarden item
 * "hakkaGPT V2 test site login" through `pd run` (acceptance.sh says how); nothing here prints them.
 */
import { expect, test as setup } from '@playwright/test';
import { totp } from './guard-helpers';

export const LOGIN_STATE = 'test-results/playwright-site/login-state.json';

setup('log in to the test site', async ({ page }) => {
	const password = process.env.TESTUI_LOGIN_PASSWORD ?? '';
	const secret = process.env.TESTUI_LOGIN_TOTP_SECRET ?? '';
	expect(password && secret, 'TESTUI_LOGIN_PASSWORD and TESTUI_LOGIN_TOTP_SECRET').toBeTruthy();
	await page.goto('/guard/login');
	await page.locator('#password').fill(password);
	await page.getByRole('button', { name: '下一步' }).click();
	// A code logs in only once: use a step that has at least 5 s left.
	if (30_000 - (Date.now() % 30_000) < 5_000) await page.waitForTimeout(6_000);
	await page.locator('#totp').fill(totp(secret));
	await page.getByRole('button', { name: '登入', exact: true }).click();
	await expect(page).toHaveURL(/\/(\?.*)?$/);
	await page.context().storageState({ path: LOGIN_STATE });
});
