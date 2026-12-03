"""
@file input_fakes.py
@description 입력 출구와 화면 조작의 입력 테스트가 함께 쓰는 가짜 마우스와 키보드입니다(PRE-01, PC-06).
@module agent.tests.input_fakes

실제 마우스나 키보드는 건드리지 않습니다. 호스트 에이전트의 테스트와 통합 테스트가 함께 씁니다.
"""

from shared.protocol.host_input import PointerButton


class FakeInputDevice:
    """낸 입력을 차례로 적어 두는 가짜 마우스와 키보드."""

    def __init__(self) -> None:
        # 낸 입력. 예: ("move", 10, 20), ("press", "left"), ("key_down", "ctrl")
        self.events: list[tuple[object, ...]] = []
        # 이 이름의 입력을 낼 때 실패하게 합니다(예: "press").
        self.failures: dict[str, OSError] = {}

    def _record(self, name: str, *values: object) -> None:
        failure = self.failures.get(name)
        if failure is not None:
            raise failure
        self.events.append((name, *values))

    def move_pointer(self, x: int, y: int) -> None:
        self._record("move", x, y)

    def press_button(self, button: PointerButton) -> None:
        self._record("press", button.value)

    def release_button(self, button: PointerButton) -> None:
        self._record("release", button.value)

    def turn_wheel(self, notches: int) -> None:
        self._record("wheel", notches)

    def press_key(self, key: str) -> None:
        self._record("key_down", key)

    def release_key(self, key: str) -> None:
        self._record("key_up", key)
