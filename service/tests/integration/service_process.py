"""The Agent Service as its own uvicorn process, answering with the scripted model.

`python -m tests.integration.service_process --port P`, configured by the
environment like `python -m hakka_service`. Used by the full-process test and
the voice worker's integration tests; gohakka Pro is scripted
(scripted_gohakka.py), so Hakka voice replies translate without network.
"""
import argparse

import uvicorn

from hakka_common.logs import setup_logging
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

from .conftest import TitleModel
from .scripted_gohakka import ScriptedGohakka
from .scripted_model import ScriptedModel


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    setup_logging(layer="agent-service")
    log = []

    async def scripted(*_args):
        return [ScriptedModel(log)]
    app = create_service_app(ServiceSettings(), extra_middlewares=scripted, title_model=TitleModel(),
                             translate_transport=ScriptedGohakka().transport())
    uvicorn.run(app, host="127.0.0.1", port=args.port, timeout_graceful_shutdown=10, log_config=None,
                access_log=False)


if __name__ == "__main__":
    main()
