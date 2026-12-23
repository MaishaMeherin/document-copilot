import httpx
import structlog
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from supabase import AuthError, PostgrestAPIError

log = structlog.get_logger()


async def upstream_failed(request: Request, error: Exception) -> JSONResponse:
    log.error("upstream_failed", path=request.url.path, exc_info=error)
    return JSONResponse(
        {"detail": "An upstream service failed. Please try again."},
        status_code=status.HTTP_502_BAD_GATEWAY,
    )


def add_error_handlers(app: FastAPI) -> None:
    for error in (AuthError, PostgrestAPIError, httpx.RequestError):
        app.add_exception_handler(error, upstream_failed)
