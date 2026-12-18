"""Issue, revoke and list gateway API keys.

    uv run --locked python -m hakka_gateway.cli issue --name terry
    uv run --locked python -m hakka_gateway.cli issue --name console --admin
    uv run --locked python -m hakka_gateway.cli revoke KEY_ID
    uv run --locked python -m hakka_gateway.cli list

Run from service/. Reads HAKKAGPT_GATEWAY_DATABASE_URL from the environment, or from
`--env-file PATH` for variables not already set (ADR-0006).
`issue` prints the key once, on stdout; only its SHA-256 is stored.
"""
import argparse
import os
import sys
from zoneinfo import ZoneInfo

from hakka_common.envfile import load_env_file

from .keys import KeyStore

TAIPEI = ZoneInfo("Asia/Taipei")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hakka_gateway.cli", description="Manage V2 gateway API keys.")
    parser.add_argument("--env-file", help="read settings from this file instead of the environment")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue", help="issue a new key and print it once")
    issue.add_argument("--name", required=True, help="who the key is for, e.g. terry")
    issue.add_argument("--admin", action="store_true",
                       help="an administrator key: may read the console endpoints under /api/v2/admin")
    revoke = commands.add_parser("revoke", help="revoke a key and every user token it issued, by key ID")
    revoke.add_argument("key_id")
    commands.add_parser("list", help="list key IDs, names and states (never the keys)")
    args = parser.parse_args(argv)

    environment = dict(os.environ)
    load_env_file(args.env_file, environment)
    database_url = environment.get("HAKKAGPT_GATEWAY_DATABASE_URL")
    if not database_url:
        print("HAKKAGPT_GATEWAY_DATABASE_URL is not set", file=sys.stderr)
        return 2
    store = KeyStore(database_url)
    try:
        if args.command == "issue":
            key_id, key = store.issue(args.name, admin=args.admin)
            print(f"key_id: {key_id}", file=sys.stderr)
            print(key)
            return 0
        if args.command == "revoke":
            if not store.revoke(args.key_id):
                print(f"no key with ID {args.key_id}", file=sys.stderr)
                return 1
            print(f"revoked {args.key_id}", file=sys.stderr)
            return 0
        for row in store.list():
            state = "revoked " + row.revoked_at.astimezone(TAIPEI).isoformat() if row.revoked_at else "active"
            kind = "admin" if row.admin else "ordinary"
            print(f"{row.key_id}\t{row.name}\t{kind}\t{row.created_at.astimezone(TAIPEI).isoformat()}\t{state}")
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
