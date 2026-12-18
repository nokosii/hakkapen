"""User-facing run outcomes: hakkaGPT's Coordinator records read here, the rules in voice-agent-kit.

The rules (cancellation needs saved state and stopped execution, shutdown is
interruption, ...) are voice-agent-kit's ``classify_outcome`` (#31). This module
reads the facts from hakkaGPT's own tables: the run row and its Coordinator
commands. A run the Coordinator recorded as never executed (a `not_executed`
command) counts as never started, so its confirmed stop is `cancelled`.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session
from voice_agent_kit.service.outcomes import RunFacts, RunOutcome, classify_outcome

from .models import Command, Run, RunState

__all__ = ["RunOutcome", "classify_run_outcome"]


def _has_command(db: Session, run: Run, kind: str) -> bool:
    return db.scalar(select(Command.command_id).where(
        Command.run_id == run.run_id, Command.kind == kind).limit(1)) is not None


def classify_run_outcome(db: Session, run: Run | None, *, never_started: bool = False,
                         saved_ending: str | None = None, limit_reason: str | None = None,
                         conversation_deleted: bool = False) -> RunOutcome:
    """The outcome a user sees for ``run``; the original native receipt stays unchanged."""
    if run is None:
        return classify_outcome(None)
    never_started = never_started or _has_command(db, run, "not_executed")
    facts = RunFacts(terminal=run.state == RunState.TERMINAL, owner_stopped=bool(run.owner_stopped),
                     persisted=bool(run.persisted), outcome=run.outcome)
    return classify_outcome(facts, never_started=never_started, shutdown=_has_command(db, run, "shutdown"),
                            cancelled=_has_command(db, run, "cancel"), saved_ending=saved_ending,
                            limit_reason=limit_reason, conversation_deleted=conversation_deleted)
