"""Hakka voice replies (#13, ADR-0017): hakkaGPT's storage of the units gohakka-kit translates.

A Hakka voice turn is a voice request whose accepted final is Hakka. Its
reply is translated unit by unit by gohakka-kit's ``HakkaReply`` (#31): the
dialect is the turn's (the session dialect its speech was recognised in,
never a process-wide setting) and each unit's engine is chosen by length as
in text mode (ADR-0009). Text the assistant wraps in ``⟦…⟧`` (Morari-work#336,
ADR-0020) is never sent to translation and is shown as written; the marks
never reach any output, in any turn.

Each unit is stored here (``hakka_reply_units``) before it is sent; the
request's status lists the same units (`TextAcceptance.units`) and history
shows them (`present_hakka_history`). The native events, the model context
and the stored messages keep what the assistant wrote, marks included.
"""
from gohakka_kit.core.reply_units import MANDARIN_LABEL
from gohakka_kit.core.reply_units import present_hakka_history as present_units
from sqlalchemy import select

from .models import ReplyUnitRow
from .schemas import ReplyUnit


def stored_unit(row: ReplyUnitRow) -> ReplyUnit:
    return ReplyUnit(index=row.unit_index, language=row.language, dialect=row.dialect, text=row.display,
                     label=MANDARIN_LABEL if row.language == "zh" else None)


def read_turn_units(db, request_id: str) -> list[ReplyUnit]:
    """A Hakka voice turn's units, in order."""
    return [stored_unit(row) for row in db.scalars(
        select(ReplyUnitRow).where(ReplyUnitRow.request_id == request_id).order_by(ReplyUnitRow.unit_index))]


def read_message_units(db, session_id: str, reply_ids) -> dict[str, list[ReplyUnitRow]]:
    """Each listed assistant message's units, in order."""
    found: dict[str, list[ReplyUnitRow]] = {}
    if not reply_ids:
        return found
    rows = db.scalars(select(ReplyUnitRow).where(
        ReplyUnitRow.session_id == session_id, ReplyUnitRow.reply_id.in_(list(reply_ids)))
        .order_by(ReplyUnitRow.request_id, ReplyUnitRow.unit_index))
    for row in rows:
        found.setdefault(row.reply_id, []).append(row)
    return found


def present_hakka_history(message: dict, units: list[ReplyUnitRow] | None) -> dict:
    """An assistant message as shown: its units in place of the Mandarin they translate, never any marks.

    A message with units also lists them under `units`, so a client can mark
    the ones left in Mandarin with their label.
    """
    return present_units(message, units, listed=lambda row: stored_unit(row).model_dump(exclude_none=True))
