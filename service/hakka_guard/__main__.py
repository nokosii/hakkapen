"""The test site's login guard (#19).

    python -m hakka_guard serve [--host H] [--port P]
    python -m hakka_guard set-password        new password from $HAKKAGPT_GUARD_NEW_PASSWORD or stdin;
                                              every logged-in device logs in again
    python -m hakka_guard enroll-code         a one-time setup code (10 minutes) for the first second step,
                                              only while none exists
    python -m hakka_guard set-totp            TOTP key (base32) from $HAKKAGPT_GUARD_NEW_TOTP or stdin;
                                              every logged-in device logs in again
    python -m hakka_guard clear-totp          remove the TOTP key (a lost phone); devices log in again
    python -m hakka_guard status              what is set up, devices and passkeys (no secrets)
    python -m hakka_guard revoke DEVICE|all   end one logged-in device, or all
    python -m hakka_guard delete-passkey ID   remove one passkey
    python -m hakka_guard unlock IP|all       clear failure counts and locks (an owner locked out)

Settings come from HAKKAGPT_GUARD_* (see settings.py). Nothing here prints a secret, except
`enroll-code`, whose one output is the code the operator types into the login page.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time

from hakka_common.logs import setup_logging

from .crypto import hash_password, token_hash, valid_totp_secret
from .settings import GuardSettings
from .store import Store


def _secret_input(env_name: str) -> str:
    value = os.environ.get(env_name)
    if value is None:
        value = sys.stdin.readline()
    return value.strip()


def _end_all(store: Store, keep: str | None = None) -> int:
    ids = [s.id for s in store.devices() if s.id != keep]
    return len(store.end_devices(ids, time.time()))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hakka_guard")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8060)
    for name in ("set-password", "enroll-code", "set-totp", "clear-totp", "status"):
        commands.add_parser(name)
    revoke = commands.add_parser("revoke")
    revoke.add_argument("device")
    delete = commands.add_parser("delete-passkey")
    delete.add_argument("passkey")
    unlock = commands.add_parser("unlock")
    unlock.add_argument("ip")
    args = parser.parse_args(argv)
    settings = GuardSettings()

    if args.command == "serve":
        import uvicorn

        from .app import create_guard_app
        setup_logging(layer="guard")
        # No proxy headers: request.client is always the socket peer; the guard decides whom to believe.
        uvicorn.run(create_guard_app(settings), host=args.host, port=args.port, log_config=None,
                    access_log=False, proxy_headers=False, server_header=False)
        return 0

    store = Store(settings.database)
    try:
        if args.command == "set-password":
            password = _secret_input("HAKKAGPT_GUARD_NEW_PASSWORD")
            if len(password) < 12:
                print("refused: the password must have at least 12 characters", file=sys.stderr)
                return 2
            store.set_password_hash(hash_password(password))
            print(f"password set; {_end_all(store)} logged-in device(s) ended")
        elif args.command == "enroll-code":
            if any(store.second_steps().values()):
                print("refused: a second step is already set up; add more from the settings page", file=sys.stderr)
                return 2
            if not store.password_hash():
                print("refused: set the password first (set-password)", file=sys.stderr)
                return 2
            code = "-".join(secrets.token_hex(3) for _ in range(3))
            store.set_enroll_code(token_hash(code), time.time() + settings.enroll_code_seconds)
            print(code)
        elif args.command == "set-totp":
            secret = _secret_input("HAKKAGPT_GUARD_NEW_TOTP").replace(" ", "").upper()
            if not valid_totp_secret(secret):
                print("refused: not a base32 TOTP key of at least 80 bits", file=sys.stderr)
                return 2
            store.set_totp(secret)
            store.clear_enroll_code()
            print(f"TOTP key set; {_end_all(store)} logged-in device(s) ended")
        elif args.command == "clear-totp":
            store.set_totp(None)
            print(f"TOTP key removed; {_end_all(store)} logged-in device(s) ended")
        elif args.command == "status":
            steps = store.second_steps()
            print(f"password: {'set' if store.password_hash() else 'not set'}; "
                  f"totp: {'set' if steps['totp'] else 'not set'}; passkeys: {len(store.passkeys())}")
            for s in store.devices():
                print(f"device {s.id}  since {time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(s.created_at))}  "
                      f"last {time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(s.last_used_at))}  via {s.second_step}  "
                      f"{s.client_ip}  {s.user_agent[:60]}")
            for p in store.passkeys():
                print(f"passkey {p.short_id}  added {time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(p.created_at))}  "
                      f"{p.user_agent[:60]}")
        elif args.command == "revoke":
            if args.device == "all":
                print(f"{_end_all(store)} logged-in device(s) ended")
            else:
                ended = store.end_devices([args.device], time.time())
                print("ended" if ended else "no such device")
                return 0 if ended else 1
        elif args.command == "delete-passkey":
            ok = store.delete_passkey(args.passkey)
            print("deleted" if ok else "no such passkey")
            return 0 if ok else 1
        elif args.command == "unlock":
            cleared = store.clear_failures(None if args.ip == "all" else args.ip)
            print(f"{cleared} address(es) unlocked")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
