"""Exact, traceable user corrections; never present these as dictionary records."""
import json
import os
from pathlib import Path
import re

from .retrieval_queries import meaning_target


def reviewed_culture(question):
    core = meaning_target(question)
    core = re.sub(r'^(?:請)?(?:幫我)?(?:介紹|解釋|說明)\s*', '', core).strip(' ：:？?。')
    core = re.sub(r'(?:的)?(?:歷史文化背景|歷史背景|文化背景|由來|典故)$', '', core).strip()
    shared = Path(os.environ.get('HAKKA_SHARED_RULES_DIR', Path.home() / '.codex/shared/hakka'))
    deployed = Path(__file__).resolve().parents[2] / 'deploy/render/hakka'
    for root in (shared, deployed):
        path = root / 'reviewed_culture.json'
        if not path.is_file(): continue
        entries = json.loads(path.read_text(encoding='utf-8-sig'))
        return next((entry for entry in entries if core in entry['aliases']), None)
    return None
