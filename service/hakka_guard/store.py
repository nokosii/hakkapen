"""The guard's own SQLite file: one account, its logged-in devices, passkeys and failure counts.

Secrets kept here: the password's scrypt hash, the TOTP key (the file and its directory are readable by
the owner only), SHA-256 of session tokens and of the host enrolment code. Never a session token, a
password or a code in clear.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT,
    totp_secret TEXT,
    totp_last_step INTEGER NOT NULL DEFAULT -1,
    user_handle BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    second_step TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used_at REAL NOT NULL,
    user_agent TEXT NOT NULL,
    client_ip TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS passkeys (
    id TEXT PRIMARY KEY,
    short_id TEXT NOT NULL UNIQUE,
    public_key TEXT NOT NULL,
    sign_count INTEGER NOT NULL,
    transports TEXT NOT NULL,
    user_agent TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used_at REAL
);
CREATE TABLE IF NOT EXISTS failures (
    ip TEXT PRIMARY KEY,
    failures INTEGER NOT NULL,
    locked_until REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS enroll_code (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL
);
-- Ended logins whose V2 users the test front end has not confirmed revoking yet.
CREATE TABLE IF NOT EXISTS ended (
    device_id TEXT PRIMARY KEY,
    ended_at REAL NOT NULL
);
"""


@dataclass(frozen=True)
class Device:
    id: str
    second_step: str
    created_at: float
    last_used_at: float
    user_agent: str
    client_ip: str


@dataclass(frozen=True)
class Passkey:
    id: str
    short_id: str
    public_key: str
    sign_count: int
    transports: list[str]
    user_agent: str
    created_at: float
    last_used_at: float | None


class Store:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        old_umask = os.umask(0o077)
        try:
            self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        finally:
            os.umask(old_umask)
        os.chmod(path, 0o600)
        self.lock = threading.RLock()
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(SCHEMA)
        self._migrate_sessions_table()
        with self.tx():
            if self.db.execute("SELECT 1 FROM account").fetchone() is None:
                self.db.execute("INSERT INTO account (id, user_handle) VALUES (1, ?)", (secrets.token_bytes(32),))

    def _migrate_sessions_table(self) -> None:
        """Before the devices table had its name: end those logins (queued for the test front end)."""
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sessions'").fetchone():
            with self.tx() as db:
                db.execute("INSERT OR IGNORE INTO ended (device_id, ended_at) SELECT id, strftime('%s', 'now') "
                           "FROM sessions")
                db.execute("DROP TABLE sessions")

    @contextmanager
    def tx(self):
        """One write transaction at a time (BEGIN IMMEDIATE), also across processes (the CLI)."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def close(self):
        self.db.close()

    # --- account -----------------------------------------------------------------------------------
    def password_hash(self) -> str | None:
        return self.db.execute("SELECT password_hash FROM account").fetchone()[0]

    def set_password_hash(self, value: str) -> None:
        with self.tx() as db:
            db.execute("UPDATE account SET password_hash = ?", (value,))

    def user_handle(self) -> bytes:
        return self.db.execute("SELECT user_handle FROM account").fetchone()[0]

    def totp(self) -> tuple[str | None, int]:
        secret, last = self.db.execute("SELECT totp_secret, totp_last_step FROM account").fetchone()
        return secret, last

    def set_totp(self, secret: str | None, last_step: int = -1) -> None:
        with self.tx() as db:
            db.execute("UPDATE account SET totp_secret = ?, totp_last_step = ?", (secret, last_step))

    def use_totp(self, check) -> int | None:
        """Read the key, check the code, write the new last step: all in one transaction.

        ``check(secret, last_step) -> new_step | None``.
        """
        with self.tx() as db:
            secret, last = db.execute("SELECT totp_secret, totp_last_step FROM account").fetchone()
            if not secret:
                return None
            step = check(secret, last)
            if step is not None:
                db.execute("UPDATE account SET totp_last_step = ?", (step,))
            return step

    def second_steps(self) -> dict[str, bool]:
        return {"totp": bool(self.totp()[0]), "passkey": bool(self.passkeys())}

    # --- host enrolment code ------------------------------------------------------------------------
    def set_enroll_code(self, code_hash: str, expires_at: float) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO enroll_code (id, code_hash, expires_at) VALUES (1, ?, ?) "
                       "ON CONFLICT (id) DO UPDATE SET code_hash = excluded.code_hash, expires_at = excluded.expires_at",
                       (code_hash, expires_at))

    def enroll_code(self) -> tuple[str, float] | None:
        row = self.db.execute("SELECT code_hash, expires_at FROM enroll_code").fetchone()
        return (row[0], row[1]) if row else None

    def clear_enroll_code(self) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM enroll_code")

    # --- logged-in devices (GLOSSARY: 裝置) ---------------------------------------------------------------
    def add_device(self, device_id: str, token_hash: str, second_step: str, now: float, user_agent: str,
                    client_ip: str) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO devices (id, token_hash, second_step, created_at, last_used_at, user_agent, "
                       "client_ip) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (device_id, token_hash, second_step, now, now, user_agent[:300], client_ip))

    def device_by_token(self, token_hash: str) -> Device | None:
        row = self.db.execute("SELECT id, second_step, created_at, last_used_at, user_agent, client_ip FROM devices "
                              "WHERE token_hash = ?", (token_hash,)).fetchone()
        return Device(*row) if row else None

    def devices(self) -> list[Device]:
        rows = self.db.execute("SELECT id, second_step, created_at, last_used_at, user_agent, client_ip FROM devices "
                               "ORDER BY created_at DESC").fetchall()
        return [Device(*row) for row in rows]

    def touch_devices(self, last_used: dict[str, float]) -> None:
        if not last_used:
            return
        with self.tx() as db:
            db.executemany("UPDATE devices SET last_used_at = MAX(last_used_at, ?) WHERE id = ?",
                           [(at, sid) for sid, at in last_used.items()])

    def end_devices(self, ids: list[str], now: float) -> list[str]:
        """Delete these devices and queue their ends for the test front end. Returns those that existed."""
        ended = []
        with self.tx() as db:
            for sid in ids:
                if db.execute("DELETE FROM devices WHERE id = ?", (sid,)).rowcount:
                    db.execute("INSERT OR REPLACE INTO ended (device_id, ended_at) VALUES (?, ?)", (sid, now))
                    ended.append(sid)
        return ended

    def expired_devices(self, now: float, absolute: int, idle: int) -> list[str]:
        rows = self.db.execute("SELECT id FROM devices WHERE created_at <= ? OR last_used_at <= ?",
                               (now - absolute, now - idle)).fetchall()
        return [row[0] for row in rows]

    def pending_ends(self) -> list[str]:
        return [row[0] for row in self.db.execute("SELECT device_id FROM ended ORDER BY ended_at").fetchall()]

    def end_delivered(self, device_id: str) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM ended WHERE device_id = ?", (device_id,))

    def drop_old_ends(self, before: float) -> list[str]:
        with self.tx() as db:
            old = [row[0] for row in db.execute("SELECT device_id FROM ended WHERE ended_at < ?", (before,))]
            db.execute("DELETE FROM ended WHERE ended_at < ?", (before,))
            return old

    # --- passkeys -----------------------------------------------------------------------------------
    def passkeys(self) -> list[Passkey]:
        rows = self.db.execute("SELECT id, short_id, public_key, sign_count, transports, user_agent, created_at, "
                               "last_used_at FROM passkeys ORDER BY created_at").fetchall()
        return [Passkey(*row[:4], json.loads(row[4]), *row[5:]) for row in rows]

    def passkey(self, credential_id: str) -> Passkey | None:
        return next((p for p in self.passkeys() if p.id == credential_id), None)

    def add_passkey(self, credential_id: str, public_key: str, sign_count: int, transports: list[str],
                    user_agent: str, now: float) -> str:
        short_id = secrets.token_hex(6)
        with self.tx() as db:
            db.execute("INSERT INTO passkeys (id, short_id, public_key, sign_count, transports, user_agent, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (credential_id, short_id, public_key, sign_count, json.dumps(transports), user_agent[:300], now))
        return short_id

    def advance_passkey(self, credential_id: str, old: int, new: int, now: float) -> bool:
        """Compare-and-set the signature counter: of two concurrent logins only one passes; a passkey
        deleted meanwhile does not pass."""
        with self.tx() as db:
            return db.execute("UPDATE passkeys SET sign_count = ?, last_used_at = ? WHERE id = ? AND sign_count = ?",
                              (new, now, credential_id, old)).rowcount == 1

    def delete_passkey(self, short_id: str) -> bool:
        with self.tx() as db:
            return db.execute("DELETE FROM passkeys WHERE short_id = ?", (short_id,)).rowcount == 1

    # --- failure counts (survive restarts) ----------------------------------------------------------
    def failure_row(self, ip: str) -> tuple[int, float]:
        row = self.db.execute("SELECT failures, locked_until FROM failures WHERE ip = ?", (ip,)).fetchone()
        return (row[0], row[1]) if row else (0, 0.0)

    def save_failures(self, ip: str, failures: int, locked_until: float) -> None:
        with self.tx() as db:
            if failures == 0 and locked_until == 0:
                db.execute("DELETE FROM failures WHERE ip = ?", (ip,))
            else:
                db.execute("INSERT INTO failures (ip, failures, locked_until) VALUES (?, ?, ?) ON CONFLICT (ip) "
                           "DO UPDATE SET failures = excluded.failures, locked_until = excluded.locked_until",
                           (ip, failures, locked_until))

    def clear_failures(self, ip: str | None = None) -> int:
        with self.tx() as db:
            if ip is None:
                return db.execute("DELETE FROM failures").rowcount
            return db.execute("DELETE FROM failures WHERE ip = ?", (ip,)).rowcount

    def prune_failures(self, now: float, keep: int) -> None:
        """Bound the tracked sources: drop the oldest unlocked ones beyond ``keep``."""
        with self.tx() as db:
            db.execute("DELETE FROM failures WHERE locked_until < ? AND ip NOT IN (SELECT ip FROM failures "
                       "ORDER BY locked_until DESC LIMIT ?)", (now, keep))
