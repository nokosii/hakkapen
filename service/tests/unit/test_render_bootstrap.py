from pathlib import Path, PurePosixPath
import runpy
from types import SimpleNamespace

from hakka_service import storage_health


class FakePosixPath(PurePosixPath):
    def resolve(self):
        return self


def test_root_filesystem_does_not_count_as_a_data_volume(monkeypatch):
    monkeypatch.setattr(storage_health, 'Path', FakePosixPath)
    monkeypatch.setattr(storage_health, 'os', SimpleNamespace(name='posix', path=SimpleNamespace(ismount=lambda path: str(path) == '/')))
    assert storage_health.data_volume_mounted('/var/data/hakkapen/local-chat.sqlite3') is False


def test_data_mount_contains_the_chat_database(monkeypatch):
    monkeypatch.setattr(storage_health, 'Path', FakePosixPath)
    monkeypatch.setattr(storage_health, 'os', SimpleNamespace(name='posix', path=SimpleNamespace(ismount=lambda path: str(path) == '/var/data')))
    assert storage_health.data_volume_mounted('/var/data/hakkapen/local-chat.sqlite3') is True


def test_seed_refresh_never_overwrites_chat_history(tmp_path):
    start = Path(__file__).resolve().parents[3] / 'deploy/render/start.py'
    seed_knowledge = runpy.run_path(str(start))['seed_knowledge']
    seed = tmp_path / 'seed.sqlite3'; seed.write_bytes(b'knowledge-version-one')
    data = tmp_path / 'persistent'
    target = seed_knowledge(seed, data)
    chat = data / 'local-chat.sqlite3'; chat.write_bytes(b'private-history')
    assert target.read_bytes() == b'knowledge-version-one'
    seed_knowledge(seed, data)
    seed.write_bytes(b'knowledge-version-two')
    seed_knowledge(seed, data)
    assert target.read_bytes() == b'knowledge-version-two'
    assert chat.read_bytes() == b'private-history'


def test_manual_deploy_generates_and_reuses_a_private_internal_key(tmp_path):
    start = Path(__file__).resolve().parents[3] / 'deploy/render/start.py'
    get_key = runpy.run_path(str(start))['internal_api_key']
    data = tmp_path / 'persistent'
    generated = get_key({}, data)
    assert len(generated) >= 32
    assert get_key({}, data) == generated
    assert (data / 'internal-api-key').read_text().strip() == generated
    assert get_key({'HAKKA_LOCAL_API_KEY': 'explicit-environment-key'}, data) == 'explicit-environment-key'
    assert (data / 'internal-api-key').read_text().strip() == generated
