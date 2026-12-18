/**
 * The test site's login (#19) in a real Chromium against a running site (guard.config.ts): first setup with the
 * host's one-time code, password + TOTP, a passkey added in settings and used alone and as the second step, an
 * unknown passkey and a wrong code refused, logout, and one device revoking another. Screens are checked at
 * 1440 and 390 px in light and dark: no sideways scrolling, every control at least 44 px, text at least 16 px.
 */
import { expect, test, type BrowserContext, type CDPSession, type Page } from '@playwright/test';
import { generateKeyPairSync, randomBytes } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { nextStep, resetGuard, site, totp } from './guard-helpers';

const PASSWORD = process.env.GUARD_E2E_PASSWORD ?? '';
const SHOTS = process.env.TESTUI_SHOTS_DIR ? `${process.env.TESTUI_SHOTS_DIR}/guard` : 'test-results/shots/guard';
const WIDTHS = [
	{ name: '1440', width: 1440, height: 900 },
	{ name: '390', width: 390, height: 844 }
];

test.describe.configure({ mode: 'serial' });

let secret = '';
const consoleErrors: string[] = [];
const forwarded = process.env.GUARD_E2E_FORWARDED_FOR;
/** A second browser (another device), with the same address claim as the project's own. */
const deviceOptions = { ignoreHTTPSErrors: true, extraHTTPHeaders: forwarded ? { 'X-Forwarded-For': forwarded } : undefined };

function watch(page: Page) {
	page.on('console', (message) => {
		// The browser logs every refused request; those statuses are what these tests expect.
		if (message.type() === 'error' && !/status of (401|409|429)/.test(message.text())) consoleErrors.push(message.text());
	});
	page.on('pageerror', (error) => consoleErrors.push(String(error)));
}

/** Size and layout rules of ui-baseline, on what is visible now. */
async function checkLayout(page: Page, label: string) {
	const problems = await page.evaluate(() => {
		const out: string[] = [];
		const root = document.scrollingElement!;
		if (root.scrollWidth > window.innerWidth + 1) out.push(`sideways scroll ${root.scrollWidth} > ${window.innerWidth}`);
		for (const el of Array.from(document.querySelectorAll<HTMLElement>('button, a, input, summary'))) {
			const box = el.getBoundingClientRect();
			if (!box.width || !box.height || getComputedStyle(el).visibility === 'hidden') continue;
			if (box.height < 44 || box.width < 44) out.push(`small control "${(el.textContent || el.id).trim()}" ${Math.round(box.width)}x${Math.round(box.height)}`);
			if (box.right > window.innerWidth + 1) out.push(`control off screen "${(el.textContent || el.id).trim()}"`);
		}
		// A one-sentence notice wraps only on a narrow screen (a defect seen at 1440: its last 2 characters alone).
		if (window.innerWidth >= 1000) {
			for (const notice of Array.from(document.querySelectorAll<HTMLElement>('.notice:not([hidden])'))) {
				const range = document.createRange();
				range.selectNodeContents(notice);
				const lines = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
				if (lines > 1) out.push(`notice wraps on a wide screen: "${notice.textContent}" (${lines} lines)`);
			}
		}
		const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
		while (walker.nextNode()) {
			const parent = walker.currentNode.parentElement;
			if (!parent || !walker.currentNode.textContent?.trim() || parent.closest('[hidden]')) continue;
			const size = parseFloat(getComputedStyle(parent).fontSize);
			if (size < 16) out.push(`text below 16px: "${walker.currentNode.textContent.trim().slice(0, 20)}" ${size}px`);
		}
		return out;
	});
	expect(problems, label).toEqual([]);
}

async function shoot(page: Page, name: string) {
	mkdirSync(SHOTS, { recursive: true });
	const original = page.viewportSize();
	for (const scheme of ['light', 'dark'] as const) {
		await page.emulateMedia({ colorScheme: scheme });
		for (const size of WIDTHS) {
			await page.setViewportSize({ width: size.width, height: size.height });
			await checkLayout(page, `${name} ${size.name} ${scheme}`);
			await page.screenshot({ path: `${SHOTS}/${name}-${size.name}-${scheme}.png`, fullPage: true });
		}
	}
	await page.emulateMedia({ colorScheme: 'light' });
	if (original) await page.setViewportSize(original);
}

async function authenticator(context: BrowserContext, page: Page): Promise<{ cdp: CDPSession; id: string }> {
	const cdp = await context.newCDPSession(page);
	await cdp.send('WebAuthn.enable');
	const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', {
		options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true }
	});
	return { cdp, id: authenticatorId };
}

async function logInWithTotp(page: Page, code: string) {
	await page.goto('/guard/login');
	await page.locator('#password').fill(PASSWORD);
	await page.getByRole('button', { name: '下一步' }).click();
	await page.locator('#totp').fill(code);
	await page.getByRole('button', { name: '登入', exact: true }).click();
	await expect(page).toHaveURL(/\/(\?.*)?$/);
}

test.beforeAll(() => {
	expect(PASSWORD.length, 'GUARD_E2E_PASSWORD').toBeGreaterThanOrEqual(12);
	resetGuard(PASSWORD);
	site(['guard-revoke', 'all']);
});

test.afterAll(() => {
	expect(consoleErrors).toEqual([]);
});

test('a visitor without a login sees only the login page', async ({ page }) => {
	watch(page);
	const response = await page.goto('/console/');
	expect(page.url()).toContain('/guard/login?next=/console/');
	expect(response?.status()).toBe(200);
	await expect(page.getByRole('heading', { name: '首次設定' })).toBeVisible();
	await shoot(page, '01-login-first-setup');
});

test('first setup with the host code and a TOTP app; the confirming code does not log in', async ({ page }) => {
	watch(page);
	const code = site(['guard-enroll-code']);
	await page.goto('/guard/login');
	await page.locator('#setup-password').fill(PASSWORD);
	await page.getByLabel('設定碼').fill('wrong-code');
	await page.locator('#setup-form').getByRole('button', { name: '下一步' }).click();
	await expect(page.locator('#notice')).toHaveText('密碼或設定碼不對。');
	await page.getByLabel('設定碼').fill(code);
	await page.locator('#setup-form').getByRole('button', { name: '下一步' }).click();
	await page.getByRole('button', { name: '設定驗證器 App' }).click();
	await expect(page.locator('#setup-qr')).toBeVisible();
	await page.getByText('無法掃描時手動輸入').click();
	secret = (await page.locator('#setup-secret').textContent())!.trim();
	expect(secret).toMatch(/^[A-Z2-7]{32}$/);
	await shoot(page, '02-setup-totp');
	const confirming = totp(secret);
	await page.getByLabel('App 上的驗證碼').fill(confirming);
	await page.getByRole('button', { name: '完成設定' }).click();
	await expect(page.locator('#notice')).toHaveText('設定完成，請登入。');
	await expect(page.locator('#setup')).toBeHidden();
	// the code that confirmed the key cannot log in
	await page.locator('#password').fill(PASSWORD);
	await page.getByRole('button', { name: '下一步' }).click();
	await page.locator('#totp').fill(confirming);
	await page.getByRole('button', { name: '登入', exact: true }).click();
	await expect(page.locator('#notice')).toHaveText('驗證碼不對或已用過，請等下一組。');
});

test('password then TOTP: a wrong password and a wrong code are refused, the right ones log in', async ({ page }) => {
	watch(page);
	await page.goto('/guard/login');
	await shoot(page, '03-login');
	await page.locator('#password').fill('not the password');
	await page.getByRole('button', { name: '下一步' }).click();
	await expect(page.locator('#notice')).toHaveText('密碼不對。');
	await shoot(page, '04-login-wrong-password');
	await page.locator('#password').fill(PASSWORD);
	await page.getByRole('button', { name: '下一步' }).click();
	await expect(page.locator('#totp')).toBeVisible();
	await shoot(page, '05-login-second-step');
	const wrong = totp(secret) === '000000' ? '111111' : '000000';
	await page.locator('#totp').fill(wrong);
	await page.getByRole('button', { name: '登入', exact: true }).click();
	await expect(page.locator('#notice')).toHaveText('驗證碼不對或已用過，請等下一組。');
	await shoot(page, '06-login-wrong-code');
	await nextStep();
	await page.locator('#totp').fill(totp(secret));
	await page.getByRole('button', { name: '登入', exact: true }).click();
	await expect(page).toHaveURL(/\/(\?.*)?$/);
	await expect(page.getByTestId('guard-settings')).toBeVisible();
	// a logged-in visitor sent to the login page with a crafted "next" stays on this site
	for (const next of ['/%09/evil.example', '//evil.example', '/%5Cevil.example', 'https://evil.example', '/%0A/evil.example',
		'/.//evil.example', '/..//evil.example', '/a/..//evil.example', '/%2e//evil.example', '/./%2F/evil.example']) {
		await page.goto(`/guard/login?next=${next}`);
		await page.waitForURL((url) => !url.pathname.startsWith('/guard/login'));
		expect(new URL(page.url()).origin, next).toBe(new URL(process.env.TESTUI_URL!).origin);
		await expect(page.getByTestId('guard-settings')).toBeVisible(); // let the page finish loading
	}
	// the console and the API docs open now
	expect((await page.request.get('/console/api/sessions')).status()).not.toBe(401);
	expect((await page.request.get('/openapi.json')).status()).toBe(200);
});

test('a passkey added in settings logs in alone and as the second step; logout ends the login', async ({ page, context }) => {
	watch(page);
	await nextStep();
	await logInWithTotp(page, totp(secret));
	const key = await authenticator(context, page);
	await page.getByTestId('guard-settings').click();
	await expect(page.getByRole('heading', { name: '登入與裝置' })).toBeVisible();
	await page.getByRole('button', { name: '新增' }).click();
	await expect(page.locator('#notice')).toHaveText('已新增 passkey。');
	await expect(page.locator('#passkeys li[data-passkey]')).toHaveCount(1);
	// the same device again: the browser refuses (excludeCredentials) and the page says why
	await page.getByRole('button', { name: '新增' }).click();
	await expect(page.locator('#notice')).toHaveText('這台裝置已有 passkey，直接用它登入。');
	await page.locator('#notice').evaluate((n) => (n.hidden = true));
	await shoot(page, '07-settings');

	await page.getByRole('button', { name: '登出' }).first().click();
	await expect(page).toHaveURL(/\/guard\/login\?out=1$/);
	await expect(page.locator('#notice')).toHaveText('已登出。');
	await shoot(page, '08-logged-out');
	await page.goBack();
	await expect(page).toHaveURL(/\/guard\/login/);
	expect((await page.request.post('/testui/token', { data: { user_id: 'tester-a' } })).status()).toBe(401);

	await page.goto('/guard/login');
	await page.getByRole('button', { name: '用 passkey 登入' }).click();
	await expect(page).toHaveURL(/\/(\?.*)?$/);
	await page.goto('/guard/settings');
	await page.getByRole('button', { name: '登出' }).first().click();
	await expect(page).toHaveURL(/out=1/);

	await page.locator('#password').fill(PASSWORD);
	await page.getByRole('button', { name: '下一步' }).click();
	await page.getByRole('button', { name: '用 passkey 驗證' }).click();
	await expect(page).toHaveURL(/\/(\?.*)?$/);
	await key.cdp.send('WebAuthn.removeVirtualAuthenticator', { authenticatorId: key.id });
});

test('a passkey this site never registered is refused, even under a registered credential ID', async ({ browser }) => {
	const context = await browser.newContext(deviceOptions);
	const page = await context.newPage();
	watch(page);
	await page.goto('/guard/login');
	const key = await authenticator(context, page);
	// The browser offers only credentials the options list, so the impostor takes a registered ID (public
	// in those options) with a key of its own: only the server's signature check can refuse it.
	const options = await (await page.request.post('/guard/api/passwordless/options', { data: {}, headers: { Origin: new URL(page.url()).origin } })).json();
	const registeredId = Buffer.from(options.allowCredentials[0].id, 'base64url').toString('base64');
	const { privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
	await key.cdp.send('WebAuthn.addCredential', {
		authenticatorId: key.id,
		credential: {
			credentialId: registeredId,
			isResidentCredential: true,
			rpId: new URL(page.url()).hostname,
			privateKey: privateKey.export({ type: 'pkcs8', format: 'der' }).toString('base64'),
			userHandle: randomBytes(16).toString('base64'),
			signCount: 1
		}
	});
	await page.getByRole('button', { name: '用 passkey 登入' }).click();
	await expect(page.locator('#notice')).toHaveText('passkey 沒有通過，請改用驗證碼登入。');
	await shoot(page, '09-unknown-passkey');
	expect((await page.request.get('/guard/api/state')).ok()).toBe(true);
	expect(await (await page.request.get('/guard/api/state')).json()).toMatchObject({ loggedIn: false });
	await context.close();
});

test('one device revokes another; the revoked one must log in again at its next request', async ({ page, browser }) => {
	watch(page);
	site(['guard-revoke', 'all']); // the logins of the tests above
	await nextStep();
	await logInWithTotp(page, totp(secret));
	const other = await browser.newContext({ ...deviceOptions, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
	const phone = await other.newPage();
	watch(phone);
	await nextStep();
	await logInWithTotp(phone, totp(secret));
	const phoneDevice = (await (await phone.request.get('/guard/api/me')).json()).device as string;

	await page.goto('/guard/settings');
	await expect(page.locator('#devices li[data-device]')).toHaveCount(2);
	await shoot(page, '10-settings-two-devices');
	page.once('dialog', (dialog) => dialog.accept());
	await page.locator(`#devices li[data-device="${phoneDevice}"]`).getByRole('button', { name: '撤銷' }).click();
	await expect(page.locator('#notice')).toHaveText('已撤銷。');
	await expect(page.locator('#devices li[data-device]')).toHaveCount(1);

	await phone.reload();
	await expect(phone).toHaveURL(/\/guard\/login\?next=/);
	expect((await phone.request.post('/testui/token', { data: { user_id: 'tester-a' } })).status()).toBe(401);
	await other.close();
});
