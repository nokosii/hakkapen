/**
 * Which simulated user IDs each test login (a guard device, #19) has exchanged V2 tokens for.
 *
 * When a login ends (logout, revoked, expired) the guard tells this server, which calls V2 "revoke user"
 * for each of these IDs, so the tokens this device holds, its open streams and voice rooms all end. The
 * ledger is written to a file (HAKKA_TESTUI_LEDGER_FILE, mode 600, replaced atomically) so a restart of
 * this server cannot make a later logout revoke nobody; without the setting it lives in memory only.
 */
import { closeSync, existsSync, fsyncSync, openSync, readFileSync, renameSync, writeSync } from 'node:fs';

const ENDED_KEPT = 10_000;

export class MintedUsers {
	private readonly byLogin = new Map<string, Set<string>>();
	/** Logins that ended in this process's life: a token minted for one of them meanwhile is revoked at once. */
	private readonly ended = new Set<string>();

	constructor(private readonly file = '') {
		if (file && existsSync(file)) {
			try {
				const saved = JSON.parse(readFileSync(file, 'utf8')) as Record<string, string[]>;
				for (const [loginId, users] of Object.entries(saved)) this.byLogin.set(loginId, new Set(users));
			} catch {
				// Unreadable (cut short by a crash): keep it aside for a look, start empty rather than not at all.
				renameSync(file, `${file}.unreadable-${Date.now()}`);
				console.error(JSON.stringify({ ts: new Date().toISOString(), level: 'ERROR', logger: 'testui.ledger', layer: 'testui', message: 'ledger_unreadable' }));
			}
		}
	}

	record(loginId: string, userId: string): void {
		let users = this.byLogin.get(loginId);
		if (!users) this.byLogin.set(loginId, (users = new Set()));
		if (users.has(userId)) return;
		users.add(userId);
		this.save();
	}

	/** Undo a `record` whose exchange failed (only when it had added the user). */
	unrecord(loginId: string, userId: string): void {
		const users = this.byLogin.get(loginId);
		if (!users?.delete(userId)) return;
		if (!users.size) this.byLogin.delete(loginId);
		this.save();
	}

	/** The user IDs this login has minted tokens for, in first-minted order. */
	usersOf(loginId: string): string[] {
		return [...(this.byLogin.get(loginId) ?? [])];
	}

	/** Forget a login (after revoking its users) and return what it had. */
	forget(loginId: string): string[] {
		const users = this.usersOf(loginId);
		if (this.byLogin.delete(loginId)) this.save();
		return users;
	}

	/** Keep only these users of the login (the ones still to revoke); memory first, then the file. */
	keepOnly(loginId: string, users: string[]): void {
		if (users.length) this.byLogin.set(loginId, new Set(users));
		else this.byLogin.delete(loginId);
		this.save();
	}

	end(loginId: string): void {
		this.ended.add(loginId);
		if (this.ended.size > ENDED_KEPT) this.ended.delete(this.ended.values().next().value!);
	}

	hasEnded(loginId: string): boolean {
		return this.ended.has(loginId);
	}

	private save(): void {
		if (!this.file) return;
		const data = Object.fromEntries([...this.byLogin].map(([loginId, users]) => [loginId, [...users]]));
		const tmp = `${this.file}.tmp`;
		const fd = openSync(tmp, 'w', 0o600);
		try {
			writeSync(fd, JSON.stringify(data));
			fsyncSync(fd); // on disk before it replaces the old file
		} finally {
			closeSync(fd);
		}
		renameSync(tmp, this.file);
	}
}

/** The one ledger of this server process. */
export const mintedUsers = new MintedUsers(process.env.HAKKA_TESTUI_LEDGER_FILE ?? '');
