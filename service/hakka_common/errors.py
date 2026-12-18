"""One error shape for every V2 HTTP error: a fixed code and one sentence.

Never a path, an internal address, a stack trace or framework detail (ADR-0016).
"""
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# A caller's user ID: visible ASCII without spaces, as the calling product names it.
USER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$"


class ErrorResponse(BaseModel):
    """Every error: a fixed code and one sentence; never a path, address or stack trace."""
    error: str = Field(description="Fixed machine-readable error code.", examples=["invalid_api_key"])
    message: str = Field(description="One human-readable sentence.", examples=["A valid API key is required."])


class ApiError(Exception):
    """A refusal with its HTTP status, fixed code and sentence."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def error_response(status: int, code: str, message: str, headers=None) -> JSONResponse:
    return JSONResponse(status_code=status, content=ErrorResponse(error=code, message=message).model_dump(),
                        headers=headers)

