"""Every error the public gateway answers, by its fixed code, and how OpenAPI shows them.

The gateway's refusals take their status and sentence from here, so the
documented examples are exactly what a caller receives. Each route lists the
codes it can answer (`documented`); OpenAPI then shows, per status, which codes
occur, when, and one example body for each.
"""
from hakka_common.errors import ErrorResponse

# code: (HTTP status, the sentence sent, when it happens: for the documentation only)
ERRORS: dict[str, tuple[int, str, str]] = {
    "invalid_user_id": (400, "The X-User-ID header is missing or invalid.",
                        "An API key was sent without a valid `X-User-ID` (1-128 letters, digits and `._:@-`)."),
    "invalid_api_key": (401, "A valid API key is required.",
                        "No credential, or an unknown or revoked API key (a user token where only a key is "
                        "accepted counts as none)."),
    "invalid_token": (401, "The user token is invalid or expired.",
                      "The user token expired, its user or API key was revoked, or `X-User-ID` names another "
                      "user. Mint a new token on your server; a second 401 means the user must log in again."),
    "admin_key_required": (403, "An administrator API key is required.",
                           "A valid ordinary API key or user token on an administrator read."),
    "session_not_found": (404, "The session was not found.",
                          "No such session for this user: it does not exist, is another user's, or was deleted."),
    "request_not_found": (404, "The request was not found.",
                          "No such request (or utterance) in this session for this user."),
    "request_id_conflict": (409, "This request ID was already used for a different message.",
                            "The `request_id` was already used for another text or another session."),
    "command_id_conflict": (409, "This command ID was already used for a different operation.",
                            "The `command_id` was already used for another stop or promotion."),
    "request_not_promotable": (409, "Only a queued text message can be promoted.",
                               "The request is not a queued text message (a voice utterance, or no longer queued)."),
    "voice_conflict": (409, "This request is not an utterance of this session.",
                       "The `request_id` is not a voice utterance of this session."),
    "voice_recovery_pending": (409, "A restart ended this utterance; speak again.",
                               "A service restart ended this utterance; it will end `interrupted` on its own."),
    "invalid_request": (422, "The request is invalid.",
                        "The body, a path or a query parameter does not match this operation's schema."),
    "invalid_history_cursor": (422, "The history cursor is invalid.",
                               "`cursor` is not a `next_cursor` this session gave."),
    "pending_input_limit": (429, "This session has too many pending messages; wait and retry.",
                            "The session already has the most queued messages allowed (5 by default); send it "
                            "again with the same `request_id` once one has finished."),
    "agent_service_unavailable": (503, "The assistant is unavailable; keep the request ID and retry.",
                                  "The assistant or its database could not be reached. Retry with the same IDs; "
                                  "nothing runs twice."),
    "not_found": (404, "No such endpoint.", "No route has this path."),
    "method_not_allowed": (405, "This method is not allowed here.", "The path exists but not with this method."),
    "voice_unavailable": (503, "Voice is not configured.", "This deployment has no voice (LiveKit) configured."),
}


def error(code: str) -> tuple[int, str, str]:
    """The `(status, code, sentence)` of a refusal, for `ApiError(*error(code))`."""
    status, message, _ = ERRORS[code]
    return status, code, message


def documented(*codes: str) -> dict:
    """OpenAPI `responses` for these error codes: one entry per status, each code explained with an example."""
    responses: dict[int, dict] = {}
    for code in dict.fromkeys(codes):
        status, message, when = ERRORS[code]
        entry = responses.setdefault(status, {"model": ErrorResponse, "description": "",
                                              "content": {"application/json": {"examples": {}}}})
        entry["description"] += f"{chr(10) if entry['description'] else ''}- `{code}`: {when}"
        entry["content"]["application/json"]["examples"][code] = {
            "summary": code, "value": {"error": code, "message": message}}
    return responses


# What every route acting for a user may answer, whatever it does.
AS_USER = ("invalid_user_id", "invalid_api_key", "invalid_token", "invalid_request", "agent_service_unavailable")
# What the routes for your server only (minting tokens, revoking users) may answer.
AS_KEY_HOLDER = ("invalid_user_id", "invalid_api_key", "invalid_request", "agent_service_unavailable")
# What the administrator reads may answer.
AS_ADMIN = ("invalid_api_key", "admin_key_required", "invalid_request", "agent_service_unavailable")
