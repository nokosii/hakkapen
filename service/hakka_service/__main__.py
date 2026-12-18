"""Run the Agent Service: `uv run --locked python -m hakka_service [--env-file PATH] [--host H] [--port P]`.

An environment file is read only when named explicitly; nothing loads `.env` implicitly.
The Service binds loopback by default; expose it only on an internal network.
"""
import argparse

import uvicorn

from hakka_common.envfile import load_env_file
from hakka_common.logs import setup_logging

from .server import create_service_app
from .settings import ServiceSettings


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hakka_service")
    parser.add_argument("--env-file")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8030)
    args = parser.parse_args(argv)
    load_env_file(args.env_file)
    setup_logging(layer="agent-service")
    uvicorn.run(create_service_app(ServiceSettings()), host=args.host, port=args.port,
                timeout_graceful_shutdown=10, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
