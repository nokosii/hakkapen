"""Both processes bind loopback unless told otherwise; the Service is never public by default."""
from hakka_gateway import __main__ as gateway_main
from hakka_service import __main__ as service_main


def run_args(module, monkeypatch, argv):
    seen = {}
    monkeypatch.setattr(module.uvicorn, "run", lambda app, **kwargs: seen.update(kwargs))
    monkeypatch.setattr(module, "create_service_app" if module is service_main else "create_gateway_app",
                        lambda settings: object())
    monkeypatch.setattr(module, "ServiceSettings" if module is service_main else "GatewaySettings", lambda: None)
    module.main(argv)
    return seen


def test_the_service_binds_loopback_by_default(monkeypatch):
    assert run_args(service_main, monkeypatch, [])["host"] == "127.0.0.1"


def test_the_gateway_binds_loopback_by_default(monkeypatch):
    assert run_args(gateway_main, monkeypatch, [])["host"] == "127.0.0.1"
