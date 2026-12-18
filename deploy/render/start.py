"""Run the Node front end and private Python API as one Render service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import secrets
import signal
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def internal_api_key(env, directory):
    if env.get('HAKKA_LOCAL_API_KEY'):
        return env['HAKKA_LOCAL_API_KEY']
    directory.mkdir(parents=True, exist_ok=True)
    key_file = directory / 'internal-api-key'
    try:
        descriptor = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        key = key_file.read_text(encoding='utf-8').strip()
        if len(key) < 32: raise RuntimeError('Stored internal API key is invalid; check the persistent disk.')
        return key
    key = secrets.token_urlsafe(48)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        stream.write(key + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    return key


def seed_knowledge(seed, directory):
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / 'priority-knowledge.sqlite3'
    digest = hashlib.sha256(seed.read_bytes()).hexdigest()
    stamp = directory / 'knowledge-seed.sha256'
    if not target.is_file() or not stamp.is_file() or stamp.read_text().strip() != digest:
        temporary = directory / 'priority-knowledge.seed.tmp'
        shutil.copyfile(seed, temporary)
        temporary.replace(target)
        stamp.write_text(digest + '\n')
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--env-file', type=Path)
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv
        load_dotenv(args.env_file)
    env = os.environ.copy()
    required = ['GEMINI_API_KEY', 'HAKKA_TESTUI_API_KEY']
    missing = [key for key in required if not env.get(key)]
    if not (env.get('GOHAKKA_TTS_TOKEN') or env.get('GOHAKKA_TOKEN')): missing.append('GOHAKKA_TTS_TOKEN')
    if missing: raise SystemExit('Missing environment variables: ' + ', '.join(missing))
    data = Path(env.get('HAKKA_DATA_DIR', '/var/data/hakkapen'))
    seed = Path(env.get('HAKKA_KNOWLEDGE_SEED', ROOT / 'deploy/render/seed/priority-knowledge.sqlite3'))
    database = seed_knowledge(seed, data)
    env['HAKKA_LOCAL_API_KEY'] = internal_api_key(env, data)
    port = env.get('PORT', '10000')
    backend_port = env.get('HAKKA_BACKEND_PORT', '8051')
    backend = f'http://127.0.0.1:{backend_port}'
    env.update(HAKKA_TESTUI_LOCAL_CHAT_URL=backend, HAKKA_TESTUI_LOCAL_KB_URL=backend,
               HAKKA_DEPLOYMENT_MODE='render', HAKKA_TESTUI_LEDGER_FILE=str(data / 'minted-users.json'),
               HAKKA_SHARED_RULES_DIR=str(ROOT / 'deploy/render/hakka'), HOST='0.0.0.0', PORT=port, NODE_ENV='production')
    env.setdefault('ORIGIN', env.get('RENDER_EXTERNAL_URL') or f'http://127.0.0.1:{port}')
    children = []
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
        for child in children:
            if child.poll() is None: child.terminate()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        api = subprocess.Popen([sys.executable, str(ROOT / 'scripts/serve_priority_knowledge.py'),
                                '--database', str(database), '--port', backend_port], cwd=ROOT, env=env)
        children.append(api)
        for _ in range(100):
            if stopping or api.poll() is not None: raise RuntimeError('Private API stopped before readiness')
            try:
                with urlopen(backend + '/health', timeout=1) as response:
                    if json.load(response).get('available'): break
            except OSError: time.sleep(0.2)
        else: raise RuntimeError('Private API readiness timed out')
        children.append(subprocess.Popen(['node', str(ROOT / 'testui/build')], cwd=ROOT / 'testui', env=env))
        while not stopping and all(child.poll() is None for child in children): time.sleep(0.3)
        return 0 if stopping else 1
    finally:
        stop()
        for child in children:
            try: child.wait(timeout=15)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


if __name__ == '__main__': sys.exit(main())
