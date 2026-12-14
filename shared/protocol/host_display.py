"""
@file host_display.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 표시 창의 설정(전체 화면 프로그램 위에 띄울지, 화면 캡처에 넣을지, 마크를 띄울 모니터)을 묻고 바꾸게 하는 메시지입니다(IF-03, UI-12).
@module shared.protocol.host_display

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
바꾼 값은 호스트 에이전트를 다시 띄우지 않고 바로 따릅니다.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.display import MarkMonitor

# 명령 이름.
COMMAND_DISPLAY_OPTIONS_STATUS = "display.options.status"
COMMAND_DISPLAY_OPTIONS_SET = "display.options.set"


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MonitorSize(_Message):
    """
    모니터 하나의 크기. 설정 창이 모니터를 고르는 목록에 번호와 함께 적습니다(UX-03).

    @param width: 너비(실제 화소)
    @param height: 높이(실제 화소)
    """

    width: Annotated[int, Field(ge=1)]
    height: Annotated[int, Field(ge=1)]


class DisplayOptionsData(_Message):
    """
    표시 창 설정의 지금 상태.

    @param over_fullscreen: 화면을 독점하는 프로그램(게임, 발표) 위에도 막과 마크를 띄우는지
    @param capture_included: 막과 마크의 창이 화면 캡처와 녹화에 찍히는지
    @param mark_monitor: 마크와 프라이데이 화면을 띄울 모니터
    @param panels_on_top: 판과 기능 창을 늘 다른 창 위에 두는지(UX-01). 이 값을 모르는 옛 호스트 에이전트는 적지 않습니다.
    @param monitors: 지금 꽂혀 있는 모니터들의 크기(UX-03). 주 모니터가 먼저이고 `MarkMonitor`의 순서와 같습니다.
        아직 읽지 못했거나 이 값을 모르는 옛 호스트 에이전트면 비어 있습니다.
    """

    over_fullscreen: bool
    capture_included: bool
    mark_monitor: MarkMonitor
    panels_on_top: bool = True
    monitors: tuple[MonitorSize, ...] = ()


class DisplayOptionsSetArguments(_Message):
    """
    바꿀 표시 창 설정. 적지 않은 항목은 그대로 둡니다.

    @param over_fullscreen: 화면을 독점하는 프로그램 위에도 막과 마크를 띄울지
    @param capture_included: 막과 마크의 창을 화면 캡처와 녹화에 넣을지
    @param mark_monitor: 마크와 프라이데이 화면을 띄울 모니터
    @param panels_on_top: 판과 기능 창을 늘 다른 창 위에 둘지(UX-01)
    """

    over_fullscreen: bool | None = None
    capture_included: bool | None = None
    mark_monitor: MarkMonitor | None = None
    panels_on_top: bool | None = None
