"""
@file user_profile.py
@description schema — 프라이데이가 사용자를 부르는 이름(설정 창과 첫 설정 화면에서 정함)의 요청과 응답 모양입니다.
@module backend.app.schemas.user_profile

이름을 비워 두면 프라이데이는 주어 없이 말합니다("생일을 3월 15일로 기억하겠습니다").
"""

from pydantic import BaseModel, ConfigDict, Field

# 부르는 이름의 최대 글자 수. 답마다 붙는 말이라 짧게 둡니다.
CALL_NAME_MAX_LENGTH = 20


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class UserProfileView(_Schema):
    """
    사용자 정보.

    @param call_name: 프라이데이가 사용자를 부르는 이름. 정하지 않았으면 빈 글
    """

    call_name: str


class UserProfileBody(_Schema):
    """
    사용자 정보를 바꾸는 요청.

    @param call_name: 부르는 이름. 빈 글이면 정한 이름을 지웁니다.
    """

    call_name: str = Field(max_length=CALL_NAME_MAX_LENGTH)
