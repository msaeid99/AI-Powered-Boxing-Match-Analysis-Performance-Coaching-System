"""One error format for the whole API: RFC 9457 "application/problem+json".

Every error has a "code" the web and mobile apps can check, for example
"match_not_found", instead of comparing English sentences.
"""

import logging
from http import HTTPStatus

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DataError, InterfaceError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("bas")


class FieldProblem(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    code: str
    errors: list[FieldProblem] | None = None


class AppError(Exception):
    """Raise this anywhere in the code to return a clean error response."""

    def __init__(
        self, status: int, code: str, detail: str, headers: dict | None = None
    ):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers


def _response(
    request: Request,
    status: int,
    code: str,
    detail: str,
    errors: list | None = None,
    headers=None,
) -> JSONResponse:
    problem = Problem(
        title=HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        instance=request.url.path,
        code=code,
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        return _response(request, exc.status, exc.code, exc.detail, headers=exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = HTTPStatus(exc.status_code).name.lower()
        return _response(
            request, exc.status_code, code, str(exc.detail), headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # FastAPI's default also repeats what the user sent, which would put
        # passwords into error responses. Keep only the safe parts.
        errors = [
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        return _response(
            request, 422, "validation_error", "Some fields are not valid", errors
        )

    @app.exception_handler(DataError)
    async def impossible_value(request: Request, exc: DataError):
        # For example a zero character inside a name, which PostgreSQL refuses.
        logger.warning("The database refused a value on %s", request.url.path)
        return _response(
            request, 422, "validation_error", "A value has characters we cannot save"
        )

    async def service_down(request: Request, exc: Exception):
        logger.error("Unreachable on %s: %s", request.url.path, type(exc).__name__)
        return _response(
            request,
            503,
            "service_unavailable",
            "Try again in a minute",
            headers={"Retry-After": "60"},
        )

    # The database or the video storage cannot be reached.
    for error in (OperationalError, InterfaceError, BotoCoreError, ClientError):
        app.add_exception_handler(error, service_down)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("Unhandled error on %s", request.url.path, exc_info=exc)
        return _response(request, 500, "internal_error", "Something went wrong")
