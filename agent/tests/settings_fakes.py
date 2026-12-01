"""
@file settings_fakes.py
@description 시스템 설정 테스트가 함께 쓰는 가짜 운영체제입니다(PC-03).
@module agent.tests.settings_fakes

실제 음량, 밝기, 무선 장치는 건드리지 않습니다. 호스트 에이전트의 테스트와 통합 테스트가 함께 씁니다.
"""

from agent.control.ports import RadioKind


class FakeSettings:
    """음량, 밝기, 무선 장치를 흉내 내는 가짜 운영체제."""

    def __init__(self) -> None:
        self.level: int | None = 40
        self.muted = False
        self.light: int | None = 70
        self.radios: dict[RadioKind, bool] = {RadioKind.WIFI: True, RadioKind.BLUETOOTH: False}
        self.radio_writes: list[tuple[RadioKind, bool]] = []
        self.failure: OSError | None = None
        # 모니터가 받아들이는 밝기의 단계(예: 10 단위로만 바뀌는 모니터).
        self.light_step = 1

    def volume(self) -> tuple[int, bool] | None:
        return None if self.level is None else (self.level, self.muted)

    def set_volume(self, level: int) -> None:
        if self.failure is not None:
            raise self.failure
        self.level = level

    def set_muted(self, muted: bool) -> None:
        self.muted = muted

    def brightness(self) -> int | None:
        return self.light

    def set_brightness(self, level: int) -> None:
        self.light = level - level % self.light_step

    def radio(self, kind: RadioKind) -> bool | None:
        if self.failure is not None:
            raise self.failure
        return self.radios.get(kind)

    def set_radio(self, kind: RadioKind, on: bool) -> None:
        self.radio_writes.append((kind, on))
        self.radios[kind] = on
