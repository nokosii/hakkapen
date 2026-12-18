"""Run the console server: `uv run --locked python -m hakka_console [--env-file PATH] [--host H] [--port P]`.

An environment file is read only when named explicitly; nothing loads `.env` implicitly.
It listens on loopback by default: until the test site's protection (#19) stands
in front of it, the console must not be reachable from outside this host.
"""
import argparse

import uvicorn

from hakka_common.envfile import load_env_file
from hakka_common.logs import setup_logging

from .app import create_console_app
from .settings import ConsoleSettings


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hakka_console")
    parser.add_argument("--env-file")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8050)
    args = parser.parse_args(argv)
    load_env_file(args.env_file)
    setup_logging(layer="console")
    uvicorn.run(create_console_app(ConsoleSettings()), host=args.host, port=args.port,
                log_config=None, access_log=False)


if __name__ == "__main__":
    main()
