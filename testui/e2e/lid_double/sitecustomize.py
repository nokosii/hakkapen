"""A test double for the voice worker's language identification timeout (#47), loaded only by the kit-rules run.

e2e/run.sh puts this directory on the worker's PYTHONPATH, so every worker process (the job processes included)
imports it at start. While the file named by TESTUI_LID_SLOW_FILE says `slow`, each identification first waits
past gohakka-kit's IDENTIFY_TIMEOUT, so `auto` gives up on it exactly as on a loaded host; the identification
itself, and recognition, stay real. The Playwright test writes the file between two utterances.
"""
import os
import time

_control = os.environ.get("TESTUI_LID_SLOW_FILE")
if _control:
    from gohakka_kit.voice import gohakka_stt
    from gohakka_kit.voice.language_id import LanguageClassifier

    _identify = LanguageClassifier.__call__

    def _slow_when_asked(self, samples):
        try:
            with open(_control) as file:
                slow = file.read().strip() == "slow"
        except OSError:
            slow = False
        if slow and samples.any():  # never the worker's warm-up call on silence
            time.sleep(gohakka_stt.IDENTIFY_TIMEOUT + 1.5)
        return _identify(self, samples)

    LanguageClassifier.__call__ = _slow_when_asked
