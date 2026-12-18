/**
 * Helpers for the test site's login run (guard-login.e2e.ts): TOTP codes, the site's host commands, and a
 * Chromium that trusts the site's self-signed certificate (WebAuthn refuses pages with certificate errors).
 */
import { execFileSync } from 'node:child_process';
import { createHash, createHmac, X509Certificate } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const SITE_SH = fileURLToPath(new URL('../../deploy/test-site/site.sh', import.meta.url));

export function base32Decode(text: string): Buffer {
	const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
	const out: number[] = [];
	let bits = 0;
	let value = 0;
	for (const char of text.toUpperCase().replace(/=+$/, '')) {
		value = (value << 5) | alphabet.indexOf(char);
		bits += 5;
		if (bits >= 8) {
			out.push((value >>> (bits - 8)) & 255);
			bits -= 8;
		}
	}
	return Buffer.from(out);
}

export function totp(secret: string, at = Date.now()): string {
	const counter = Buffer.alloc(8);
	counter.writeBigUInt64BE(BigInt(Math.floor(at / 30_000)));
	const mac = createHmac('sha1', base32Decode(secret)).update(counter).digest();
	const offset = mac[mac.length - 1] & 15;
	return String((mac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

/** Wait until a new 30-second step starts (a code logs in only once), with 3 s of margin. */
export async function nextStep(): Promise<void> {
	const left = 30_000 - (Date.now() % 30_000);
	await new Promise((resolve) => setTimeout(resolve, left + 1_000));
}

/** site.sh for the site under test (GUARD_E2E_SITE_ENV names its env file); secrets only via env or stdin. */
export function site(args: string[], input?: string, env: Record<string, string> = {}): string {
	return execFileSync(SITE_SH, args, {
		input,
		env: { ...process.env, HAKKAGPT_V2_TEST_ENV_FILE: process.env.GUARD_E2E_SITE_ENV ?? '', ...env },
		encoding: 'utf8',
		stdio: ['pipe', 'pipe', 'pipe']
	}).trim();
}

/** Back to "password set, no second step, nobody logged in". */
export function resetGuard(password: string): void {
	site(['guard-set-password'], `${password}\n`);
	for (const line of site(['guard-status']).split('\n')) {
		const id = /^passkey (\S+)/.exec(line)?.[1];
		if (id) site(['guard-delete-passkey', id]);
	}
	site(['guard-clear-totp']);
	site(['guard-unlock', 'all']);
}

/** Chromium flag that makes it trust exactly this certificate (no certificate-error state). */
export function trustCertificateArg(certPath: string): string {
	const spki = new X509Certificate(readFileSync(certPath)).publicKey.export({ type: 'spki', format: 'der' });
	return `--ignore-certificate-errors-spki-list=${createHash('sha256').update(spki).digest('base64')}`;
}
