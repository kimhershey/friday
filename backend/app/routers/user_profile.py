"""
@file user_profile.py
@description router 계층 — 사용자 정보(프라이데이가 부르는 이름) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.user_profile
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.user_profile import UserProfileBody, UserProfileView
from backend.app.services.user_profile_service import UserProfileService

router = APIRouter(
    prefix="/settings/profile",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_user_profile_service(request: Request) -> UserProfileService:
    """앱에 실린 사용자 정보 서비스를 꺼냅니다."""
    service: UserProfileService = request.app.state.user_profile_service
    return service


ServiceDependency = Annotated[UserProfileService, Depends(get_user_profile_service)]


@router.get("")
async def get_user_profile(service: ServiceDependency) -> UserProfileView:
    """사용자 정보를 답합니다."""
    return await service.get_profile()


@router.put("")
async def update_user_profile(service: ServiceDependency, body: UserProfileBody) -> UserProfileView:
    """부르는 이름을 바꿉니다."""
    return await service.update_profile(body)
