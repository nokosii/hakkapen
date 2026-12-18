"""Trace lines as the real worker writes them: from a job process, through LiveKit's log relay (#30).

In the worker LiveKit adds fields to log records on their way out: the job
process's root handler carries JobContext's log filter (our `log_context_fields`:
session_id, user_id), and the supervisor adds pid, job_id and room when it relays
each record from the job process to its own JSON handler. Here a real child
process writes through hakka_voice's trace writer into LiveKit's LogQueueHandler,
and this process relays it with LiveKit's LogQueueListener, the supervisor's
`ProcJobExecutor.logging_extra` and the handler of LiveKit's `setup_logging`.
`voice_utterance_trace` and `voice_reply_playback` carry only the logging
envelope and their allowed fields; other voice lines keep the job fields.

The job process is set up by hand as LiveKit's `proc_main` and `JobContext._on_setup`
do, and its log fields are those `entrypoint()` assigns; running those for real
needs a LiveKit server (the voice integration suite). The LiveKit internals used
here (`_ContextLogFieldsFilter`, `ProcJobExecutor`, `_Duplex`) are those of the
locked livekit-agents 1.6.4; recheck them when the lock moves.
"""
import asyncio
import json
import logging
import multiprocessing
import socket
from types import SimpleNamespace

from livekit.agents.cli.log import setup_logging
from livekit.agents.ipc.job_proc_executor import ProcJobExecutor
from livekit.agents.ipc.log_queue import LogQueueListener
from livekit.agents.utils.aio import duplex_unix
from voice_agent_kit.voice.voice_trace import PLAYBACK_FIELDS, TRACE_FIELDS

ENVELOPE = {"level", "name", "message", "timestamp"}
JOB_FIELDS = {"user_id", "pid", "job_id", "room"}


def job_process(log_socket: socket.socket) -> None:
    """A job process as LiveKit sets it up (ipc/job_proc_lazy_main.proc_main, JobContext._on_setup),
    then what hakka_voice.agent's entrypoint and the voice session log."""
    from livekit.agents.ipc.log_queue import LogQueueHandler
    from livekit.agents.job import JobExecutorType, _ContextLogFieldsFilter

    from hakka_voice import kit

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handler = LogQueueHandler(duplex_unix._Duplex.open(log_socket))
    root.addHandler(handler)
    job_ctx = SimpleNamespace(proc=SimpleNamespace(executor_type=JobExecutorType.PROCESS), _log_fields={})
    handler.addFilter(_ContextLogFieldsFilter(job_ctx))
    job_ctx._log_fields = {"session_id": "session-1", "user_id": "user-42"}  # as entrypoint() sets them

    traces = kit.traces("session-1")
    trace = traces.start()
    traces.finish(trace, "sent")
    traces.playback(trace.utterance_id)
    logging.getLogger("hakka-voice").info("voice_language_selected", extra={"language": "hak"})
    handler.close()


async def test_trace_lines_from_a_job_process_carry_only_their_allowed_fields(capsys):
    loop = asyncio.get_running_loop()  # the supervisor makes its futures on the running loop
    spawn = multiprocessing.get_context("spawn")
    supervisor = ProcJobExecutor(
        initialize_process_fnc=lambda proc: None, job_entrypoint_fnc=None, session_end_fnc=None,
        simulation_end_fnc=None, inference_executor=None, initialize_timeout=10, close_timeout=10,
        session_end_timeout=10, memory_warn_mb=0, memory_limit_mb=0, ping_interval=10, ping_timeout=10,
        high_ping_threshold=10, http_proxy=None, mp_ctx=spawn, loop=loop)
    supervisor._running_job = SimpleNamespace(job=SimpleNamespace(id="AJ_test", room=SimpleNamespace(name="hakka-r")))
    supervisor._pid = 4242

    def add_proc_ctx_log(record):  # SupervisedProc.start's _add_proc_ctx_log
        for key, value in supervisor.logging_extra().items():
            setattr(record, key, value)

    root = logging.getLogger()
    handlers, levels = root.handlers[:], {name: logging.getLogger(name).level
                                          for name in [None, *logging.root.manager.loggerDict]}
    setup_logging("INFO", devmode=False, console=False)  # the worker's production JSON handler
    ours, theirs = socket.socketpair()
    listener = LogQueueListener(duplex_unix._Duplex.open(ours), add_proc_ctx_log)
    child = spawn.Process(target=job_process, args=(theirs,))
    try:
        listener.start()
        child.start()
        child.join(60)
    finally:
        if child.is_alive():
            child.kill()
        theirs.close()
        listener.stop()
        root.handlers[:] = handlers
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)
    assert child.exitcode == 0

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    by_message = {line["message"]: line for line in lines}
    trace, playback = by_message["voice_utterance_trace"], by_message["voice_reply_playback"]
    assert set(trace) == ENVELOPE | set(TRACE_FIELDS)
    assert set(playback) == ENVELOPE | set(PLAYBACK_FIELDS)
    assert trace["session_id"] == playback["session_id"] == "session-1"
    assert trace["utterance_id"] == playback["utterance_id"]
    # Other voice lines keep LiveKit's job fields: the relay and the filter are really in the path.
    assert JOB_FIELDS <= set(by_message["voice_language_selected"])
