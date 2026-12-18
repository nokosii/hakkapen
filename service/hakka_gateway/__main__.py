"""Run the gateway: `uv run --locked python -m hakka_gateway [--env-file PATH] [--host H] [--port P]`.

An environment file is read only when named explicitly; nothing loads `.env` implicitly.
"""
import argparse

import uvicorn

from hakka_common.envfile import load_env_file
from hakka_common.logs import setup_logging

from .app import create_gateway_app
from .settings import GatewaySettings


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hakka_gateway")
    parser.add_argument("--env-file")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8040)
    args = parser.parse_args(argv)
    load_env_file(args.env_file)
    setup_logging(layer="gateway")
    uvicorn.run(create_gateway_app(GatewaySettings()), host=args.host, port=args.port,
                log_config=None, access_log=False)


if __name__ == "__main__":
    main()
