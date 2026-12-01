"""
@file health.py
@description 음성 엔진 서버 — 두 서버가 함께 쓰는 상태 확인 경로(`/health`)입니다.
@module engines.health

작업 실행기의 프로세스 감시와 GPU 관리자가 이 경로로 서버가 준비됐는지 봅니다.
"""

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from engines.runtime import Engine, EngineRunner, EngineState

HEALTH_PATH = "/health"


class HealthResponse(BaseModel):
    """
    서버의 상태.

    @param state: 엔진의 상태(올리는 중, 준비됨, 실패)
    """

    state: EngineState


def create_health_router[EngineT: Engine](runner: EngineRunner[EngineT]) -> APIRouter:
    """
    상태 확인 경로를 만듭니다. 준비됐으면 200, 아니면 503으로 답합니다.

    @param runner: 상태를 물을 엔진 실행기
    @returns: `/health` 하나가 있는 라우터
    """
    router = APIRouter()

    @router.get(HEALTH_PATH)
    async def health(response: Response) -> HealthResponse:
        if runner.state is not EngineState.READY:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(state=runner.state)

    return router
