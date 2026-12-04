"""HTTP exception handlers for expected domain errors."""

from fastapi import Request
from fastapi.responses import JSONResponse

from meetmind.errors import MeetMindError


async def meetmind_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Convert an expected domain error into the documented error envelope."""

    del request
    if not isinstance(exc, MeetMindError):
        raise TypeError("MeetMind error handler received an unexpected exception.")

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
        headers={"WWW-Authenticate": "X-API-Key"} if exc.status_code == 401 else None,
    )
