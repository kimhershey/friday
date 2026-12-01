"""
@file power_fakes.py
@description 전원 테스트가 함께 쓰는 가짜 운영체제입니다(PW-01).
@module agent.tests.power_fakes

실제 PC를 잠그거나 끄지 않습니다. 호스트 에이전트의 테스트와 통합 테스트가 함께 씁니다.
"""

from shared.protocol.host_control import PowerAction


class FakePower:
    """시킨 전원 동작을 적어 두는 가짜 운영체제."""

    def __init__(self) -> None:
        self.performed: list[PowerAction] = []
        # 이 PC에서 할 수 없는 동작(예: 최대 절전이 꺼져 있음).
        self.unsupported: set[PowerAction] = set()
        self.failure: OSError | None = None

    def supports(self, action: PowerAction) -> bool:
        return action not in self.unsupported

    def perform(self, action: PowerAction) -> None:
        if self.failure is not None:
            raise self.failure
        self.performed.append(action)
