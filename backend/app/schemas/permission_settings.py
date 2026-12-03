"""
@file permission_settings.py
@description schema — 설정 창의 권한 탭이 바꾸는 값(승인의 대답을 기다리는 시간, 열어도 되는 내부 주소)의 요청과 응답 모양입니다.
@module backend.app.schemas.permission_settings
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# 설정 창에서 고를 수 있는, 승인의 대답을 기다리는 시간(초). 시안 WSettings의 값입니다.
APPROVAL_WAIT_CHOICES: tuple[int, ...] = (60, 90, 120)
# 설정 창에서 더할 수 있는 내부 주소의 수.
MAX_INTERNAL_HOSTS = 20
# 주소 하나의 길이 한도. 호스트 이름의 한도(253자)보다 넉넉히 받아, 틀린 까닭을 알려 줍니다.
_MAX_HOST_TEXT = 300


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class PermissionSettingsView(_Schema):
    """
    권한 설정.

    @param approval_wait_seconds: 승인을 물은 뒤 대답을 기다리는 시간(초)
    @param approval_wait_choices: 고를 수 있는 시간(초)
    @param fixed_internal_hosts: 환경변수로 허용한 내부 주소. 화면에서 바꿀 수 없습니다.
    @param internal_hosts: 설정 창에서 더한 내부 주소
    """

    approval_wait_seconds: int
    approval_wait_choices: tuple[int, ...]
    fixed_internal_hosts: tuple[str, ...]
    internal_hosts: tuple[str, ...]


class PermissionSettingsBody(_Schema):
    """
    권한 설정을 바꾸는 요청. 적은 항목만 바꿉니다.

    @param approval_wait_seconds: 고를 수 있는 시간 가운데 하나
    @param internal_hosts: 설정 창에서 더한 내부 주소의 전체 목록(호스트 이름이나 IP)
    """

    approval_wait_seconds: int | None = None
    internal_hosts: (
        Annotated[
            tuple[Annotated[str, Field(min_length=1, max_length=_MAX_HOST_TEXT)], ...],
            Field(max_length=MAX_INTERNAL_HOSTS),
        ]
        | None
    ) = None
