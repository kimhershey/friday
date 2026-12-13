"""
@file host_quit.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 프라이데이를 끝내게 하는 메시지입니다.
@module shared.protocol.host_quit

말이나 글로 "프라이데이 종료"라고 했을 때 씁니다. 트레이의 "종료"와 같은 일입니다: 호스트 에이전트가
작업 실행기에 청하고, 작업 실행기가 프라이데이를 모두 내립니다. 인자는 `shared.protocol.host_control`의
`NoArguments`를 씁니다. 명령을 주고받는 틀(요청, 결과, 그만두기)도 그쪽의 것을 그대로 씁니다.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# 명령 이름.
COMMAND_FRIDAY_QUIT = "friday.quit"


class FridayQuitData(BaseModel):
    """
    프라이데이를 끝내기로 한 결과.

    @param delay_seconds: 몇 초 뒤에 끝내는지. 그 사이에 끝낸다는 답을 들려줍니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    delay_seconds: Annotated[float, Field(ge=0)]
