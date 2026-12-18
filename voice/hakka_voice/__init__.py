"""hakkaGPT V2 voice worker (LiveKit Agents). Built by the voice tickets (#12, #13).

The shared voice parts come from voice-agent-kit and gohakka-kit (vendor/,
#30); this package holds the product wiring (kit.py) and what only hakkaGPT
has: the voice pass, settings, the Agent Service bridge and the voice agent.
"""

from voice_agent_kit.voice.log import use_logger

# Every voice log line, the kits' included, under the logger name the
# deployment's log pipeline already knows.
use_logger("hakka-voice")
