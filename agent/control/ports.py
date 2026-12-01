"""
@file ports.py
@description PC 제어와 조회(HST-CTL) — 명령을 실제로 수행하는 쪽의 약속과 실패를 알리는 오류입니다.
@module agent.control.ports
"""

from typing import Protocol

from shared.protocol.host_control import ControlErrorCode, SystemStatusData


class ControlError(Exception):
    """명령을 하지 못했을 때의 오류. 까닭은 백엔드를 거쳐 모델과 사용자에게 전해집니다."""

    def __init__(self, code: ControlErrorCode, detail: str) -> None:
        """
        @param code: 까닭의 종류
        @param detail: 사람이 읽는 까닭. 비밀 값은 넣지 않습니다.
        """
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class SystemProbe(Protocol):
    """PC의 상태를 읽는 쪽의 약속(HST-CTL-04)."""

    async def read_status(self, process_limit: int) -> SystemStatusData:
        """
        CPU, 메모리, 디스크, 네트워크, 실행 중인 프로그램의 지금 상태를 읽습니다.

        @param process_limit: 많이 쓰는 순서로 알려 줄 프로그램의 수
        @returns: PC의 지금 상태
        """
        ...
