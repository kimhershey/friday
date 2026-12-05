"""
@file input_exit.py
@description PC 제어와 조회(HST-CTL-07) — 마우스와 키보드 입력이 나가는 하나뿐인 출구입니다(PRE-01, PRE-03).
@module agent.control.input_exit

- 입력을 내려는 쪽은 자기가 누구인지(주체) 밝히고 출구를 잡습니다. 한 번에 한 주체만 잡을 수 있습니다.
- 잡고 있는 동안 누른 버튼과 키를 적어 두었다가, 놓지 않고 끝나면 대신 놓습니다.
- 긴급 정지는 `block`으로 눌린 것을 모두 놓고, 한동안 새 입력을 받지 않습니다(HST-STAT-03, NF-11).
"""

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from agent.control.ports import InputDevice, TextController
from shared.protocol.host_input import PointerButton

logger = logging.getLogger(__name__)

# 입력을 내는 주체. 새 기능이 입력을 내려면 여기에 이름을 더합니다.
ACTOR_TEXT_ENTRY = "text_entry"
ACTOR_SCREEN_CONTROL = "screen_control"
INPUT_ACTORS: frozenset[str] = frozenset({ACTOR_TEXT_ENTRY, ACTOR_SCREEN_CONTROL})
# 긴급 정지 뒤 입력을 막고 있는 동안, 출구를 잡고 있는 것으로 알리는 이름.
HOLDER_EMERGENCY_STOP = "emergency_stop"


class InputBusyError(Exception):
    """다른 주체가 입력 출구를 잡고 있을 때의 오류."""

    def __init__(self, holder: str) -> None:
        """
        @param holder: 지금 출구를 잡고 있는 주체
        """
        super().__init__(f"입력 출구를 {holder}가 쓰고 있습니다")
        self.holder = holder


class InputHold:
    """출구를 잡은 주체가 입력을 내는 손잡이. 잡고 있는 동안에만 씁니다."""

    def __init__(self, exit_: "InputExit") -> None:
        self._exit = exit_

    def move(self, x: int, y: int) -> None:
        """마우스를 옮깁니다."""
        self._exit.refuse_if_blocked()
        self._exit.device().move_pointer(x, y)

    def press(self, button: PointerButton) -> None:
        """마우스의 버튼을 누릅니다."""
        self._exit.refuse_if_blocked()
        self._exit.device().press_button(button)
        self._exit.buttons_down.add(button)

    def release(self, button: PointerButton) -> None:
        """마우스의 버튼을 놓습니다."""
        self._exit.buttons_down.discard(button)
        self._exit.device().release_button(button)

    def wheel(self, notches: int) -> None:
        """휠을 굴립니다."""
        self._exit.refuse_if_blocked()
        self._exit.device().turn_wheel(notches)

    def key_down(self, key: str) -> None:
        """키를 누릅니다."""
        self._exit.refuse_if_blocked()
        self._exit.device().press_key(key)
        self._exit.keys_down.append(key)

    def key_up(self, key: str) -> None:
        """키를 놓습니다."""
        if key in self._exit.keys_down:
            self._exit.keys_down.remove(key)
        self._exit.device().release_key(key)

    def type_text(self, text: str) -> None:
        """지금 쓰는 창의 커서 자리에 글을 적습니다."""
        self._exit.refuse_if_blocked()
        self._exit.typist().type_text(text)


class InputExit:
    """마우스와 키보드 입력이 나가는 출구."""

    def __init__(
        self,
        *,
        device: InputDevice | None = None,
        typist: TextController | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param device: 마우스와 키 입력을 운영체제에 넣는 구현. 없으면 그 입력은 내지 못합니다.
        @param typist: 글을 적는 구현. 없으면 글은 적지 못합니다.
        @param clock: 흐른 시간을 초로 주는 함수. 긴급 정지 뒤 입력을 막는 시간을 잽니다.
        """
        self._device = device
        self._typist = typist
        self._clock = clock
        # 긴급 정지 뒤 이 시각까지는 새 입력을 받지 않습니다.
        self._blocked_until = 0.0
        self._lock = threading.Lock()
        self._holder: str | None = None
        self.buttons_down: set[PointerButton] = set()
        self.keys_down: list[str] = []

    @property
    def holder(self) -> str | None:
        """지금 출구를 잡고 있는 주체. 없으면 None."""
        return self._holder

    def device(self) -> InputDevice:
        """
        마우스와 키 입력을 넣는 구현을 내줍니다.

        @raises OSError: 이 운영체제에 구현이 없을 때
        """
        if self._device is None:
            raise OSError("이 PC에서는 마우스와 키 입력을 낼 수 없습니다.")
        return self._device

    def typist(self) -> TextController:
        """
        글을 적는 구현을 내줍니다.

        @raises OSError: 이 운영체제에 구현이 없을 때
        """
        if self._typist is None:
            raise OSError("이 PC에서는 글을 적을 수 없습니다.")
        return self._typist

    @contextmanager
    def hold(self, actor: str) -> Iterator[InputHold]:
        """
        출구를 잡습니다. 나올 때 놓지 않은 버튼과 키를 대신 놓습니다.

        @param actor: 입력을 내려는 주체(`INPUT_ACTORS`의 이름)
        @raises ValueError: 등록되지 않은 주체일 때
        @raises InputBusyError: 다른 주체가 잡고 있을 때
        """
        if actor not in INPUT_ACTORS:
            raise ValueError(f"등록되지 않은 입력 주체입니다: {actor}")

        # 1) 긴급 정지 뒤 한동안은 아무도 잡지 못합니다. 한 번에 한 주체만 잡습니다.
        self.refuse_if_blocked()
        with self._lock:
            if self._holder is not None:
                raise InputBusyError(self._holder)
            self._holder = actor
        try:
            yield InputHold(self)
        finally:
            # 2) 도중에 실패했어도 눌린 채로 두지 않습니다.
            self.release_all()
            with self._lock:
                self._holder = None

    def block(self, seconds: float) -> None:
        """
        긴급 정지: 눌려 있는 것을 모두 놓고, 한동안 새 입력을 받지 않습니다.

        출구를 잡고 입력을 내던 주체도 다음 입력에서 거절당해 그만두게 됩니다.

        @param seconds: 새 입력을 받지 않는 시간(초)
        """
        self._blocked_until = self._clock() + seconds
        self.release_all()

    def refuse_if_blocked(self) -> None:
        """
        긴급 정지 뒤 입력을 막고 있는 동안이면 거절합니다.

        @raises InputBusyError: 막고 있는 동안일 때
        """
        if self._clock() < self._blocked_until:
            raise InputBusyError(HOLDER_EMERGENCY_STOP)

    def release_all(self) -> None:
        """눌려 있는 버튼과 키를 모두 놓습니다. 긴급 정지와, 출구를 놓을 때 부릅니다."""
        device = self._device
        if device is None:
            return

        # 1) 키는 누른 순서의 거꾸로 놓습니다. 하나를 놓지 못해도 나머지를 마저 놓습니다.
        for key in reversed(self.keys_down):
            try:
                device.release_key(key)
            except OSError:
                logger.warning("눌린 키를 놓지 못했습니다: %s", key)
        self.keys_down.clear()

        # 2) 마우스의 버튼을 놓습니다.
        for button in sorted(self.buttons_down):
            try:
                device.release_button(button)
            except OSError:
                logger.warning("눌린 버튼을 놓지 못했습니다: %s", button)
        self.buttons_down.clear()
