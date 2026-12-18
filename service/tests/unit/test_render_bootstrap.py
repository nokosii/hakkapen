from pathlib import Path
import runpy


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
