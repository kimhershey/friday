"""
@file errors.py
@description 기반(SVC-CORE-02) — API 오류의 모양을 하나로 맞추고 예외를 응답으로 바꿉니다.
@module backend.app.core.errors

응답에는 오류 코드와 개발자용 설명만 담습니다. 화면에 보일 문구는 웹이 코드에 맞는
i18n 문구로 고릅니다(UI-08).
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.schemas.errors import ErrorBody, ErrorResponse

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """
    서비스와 router가 올리는 업무 오류.

    @param status_code: HTTP 상태 코드
    @param code: 웹이 문구를 고를 때 쓰는 오류 코드
    @param detail: 개발자용 설명. 비밀 값은 넣지 않습니다.
    @param data: 웹이 문구에 끼워 넣을 값. 비밀 값은 넣지 않습니다.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        *,
        data: dict[str, int | str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.data = data


def _error_response(
    status_code: int, code: str, detail: str, data: dict[str, int | str] | None = None
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, detail=detail, data=data))
    return JSONResponse(status_code=status_code, content=body.model_dump(exclude_none=True))


async def _handle_api_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ApiError)  # noqa: S101
    return _error_response(error.status_code, error.code, error.detail, error.data)


async def _handle_http_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, StarletteHTTPException)  # noqa: S101
    return _error_response(error.status_code, f"http_{error.status_code}", str(error.detail))


async def _handle_validation_error(_request: Request, _error: Exception) -> JSONResponse:
    # 받은 값을 그대로 되돌려주지 않습니다. 비밀 값이 섞여 있을 수 있습니다.
    return _error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "validation_failed",
        "요청 형식이 API 명세와 다릅니다",
    )


async def _handle_unexpected_error(_request: Request, error: Exception) -> JSONResponse:
    logger.error("처리하지 못한 오류", exc_info=error)
    return _error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "서버 안에서 오류가 났습니다",
    )


def install_error_handlers(app: FastAPI) -> None:
    """
    앱에 오류 처리기를 붙입니다.

    @param app: FastAPI 앱
    """
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)
