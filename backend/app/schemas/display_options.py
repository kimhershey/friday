"""
@file display_options.py
@description schema — 설정 창의 화면 탭(UI-12)이 읽고 바꾸는 표시 창의 설정(전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함, 마크를 띄울 모니터)의 모양입니다.
@module backend.app.schemas.display_options
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, StrictBool

from shared.domain.display import MarkMonitor


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DisplayOptionsAvailability(StrEnum):
    """표시 창의 설정을 볼 수 있는지."""

    READY = "ready"  # 호스트 에이전트가 알리고 바꿀 수 있음
    HOST_OFFLINE = "host_offline"  # 호스트 에이전트가 붙어 있지 않음
    UNSUPPORTED = "unsupported"  # 호스트 에이전트가 표시 창 없이 돌고 있음


class MonitorSizeView(_Schema):
    """
    모니터 하나의 크기. 설정 창이 모니터를 고르는 목록에 번호와 함께 적습니다(UX-03).

    @param width: 너비(실제 화소)
    @param height: 높이(실제 화소)
    """

    width: int
    height: int


class DisplayOptionsView(_Schema):
    """
    표시 창 설정의 지금 상태. 호스트 에이전트가 지금 쓰고 있는 값입니다.

    @param availability: 설정을 볼 수 있는지. 볼 수 없으면 값이 비어 있습니다.
    @param over_fullscreen: 화면을 독점하는 프로그램(게임, 발표) 위에도 막과 마크를 띄우는지
    @param capture_included: 막과 마크의 창이 화면 캡처와 녹화에 찍히는지
    @param mark_monitor: 마크와 프라이데이 화면을 띄울 모니터
    @param panels_on_top: 판과 기능 창을 늘 다른 창 위에 두는지(UX-01)
    @param monitors: 지금 꽂혀 있는 모니터들의 크기(UX-03). 주 모니터가 먼저이고 `MarkMonitor`의 순서와 같습니다.
        호스트 에이전트가 알려 주지 않았으면 비어 있습니다.
    """

    availability: DisplayOptionsAvailability
    over_fullscreen: bool | None = None
    capture_included: bool | None = None
    mark_monitor: MarkMonitor | None = None
    panels_on_top: bool | None = None
    monitors: tuple[MonitorSizeView, ...] = ()


class DisplayOptionsBody(_Schema):
    """표시 창의 설정을 바꾸는 요청. 적은 항목만 바꿉니다."""

    # "yes"나 1 같은 값을 참으로 읽지 않습니다.
    over_fullscreen: StrictBool | None = None
    capture_included: StrictBool | None = None
    mark_monitor: MarkMonitor | None = None
    panels_on_top: StrictBool | None = None
