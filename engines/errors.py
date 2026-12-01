"""
@file errors.py
@description 음성 엔진 서버 — 엔진의 오류를 HTTP 응답으로 바꾸는 공통 처리입니다.
@module engines.errors

응답에는 정해 둔 코드만 싣고 엔진의 오류 문구는 로그에만 남깁니다.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from engines.runtime import EngineNotReadyError, EngineRunError

logger = logging.getLogger(__name__)

CODE_ENGINE_NOT_READY = "engine_not_ready"
CODE_ENGINE_FAILED = "engine_failed"
CODE_REQUEST_TOO_LARGE = "request_too_large"


class RequestTooLargeError(Exception):
    """받을 수 있는 크기를 넘는 요청이 왔을 때의 오류."""


def _error(status_code: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"code": code})


async def _handle_not_ready(_request: Request, error: Exception) -> JSONResponse:
    return _error(status.HTTP_503_SERVICE_UNAVAILABLE, CODE_ENGINE_NOT_READY)


async def _handle_run_error(_request: Request, error: Exception) -> JSONResponse:
    logger.warning("엔진이 요청을 처리하지 못했습니다: %s", error)
    return _error(status.HTTP_500_INTERNAL_SERVER_ERROR, CODE_ENGINE_FAILED)


async def _handle_too_large(_request: Request, error: Exception) -> JSONResponse:
    return _error(status.HTTP_413_CONTENT_TOO_LARGE, CODE_REQUEST_TOO_LARGE)


def install_error_handlers(app: FastAPI) -> None:
    """
    엔진의 오류를 정해 둔 응답으로 바꾸는 처리기를 앱에 답니다.

    @param app: 음성 엔진 서버의 앱
    """
    app.add_exception_handler(EngineNotReadyError, _handle_not_ready)
    app.add_exception_handler(EngineRunError, _handle_run_error)
    app.add_exception_handler(RequestTooLargeError, _handle_too_large)
