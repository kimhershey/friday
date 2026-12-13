"""
@file window_backend.py
@description 표시 창 관리(HST-STAT-04) — 표시 창 프로세스가 창을 그리는 도구에 바라는 약속입니다.
@module agent.status.window_backend

창을 주문에 맞추는 쪽(`display_host`)은 이 약속으로만 창을 다루고, 도구의 구현(`webview2_windows`)은 조립에서 고릅니다.
"""

from collections.abc import Callable
from typing import Protocol

from agent.status.display_messages import WindowOrder

# 표시 창의 창 종류 이름. 전체 화면 프로그램을 가릴 때 프라이데이의 창을 빼는 데도 씁니다.
DISPLAY_WINDOW_CLASS = "FridayDisplayWindow"


class WindowBackend(Protocol):
    """창을 실제로 그리는 도구가 지킬 약속. 창을 맞추는 스레드에서 부릅니다."""

    def create(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
        """
        창을 감춘 채로 만들고 주소를 엽니다.

        @param order: 창의 이름, 종류, 여는 주소, 자리
        @param is_capture_excluded: 막과 마크의 창을 화면 캡처에서 뺄지
        """
        ...

    def place(self, order: WindowOrder) -> None:
        """창을 주문의 자리와 크기로 옮깁니다."""
        ...

    def set_visible(self, key: str, is_visible: bool) -> None:
        """창을 띄우거나 감춥니다."""
        ...

    def set_capture_excluded(self, key: str, is_excluded: bool) -> None:
        """
        이미 만든 창을 화면 캡처에서 빼거나 다시 넣습니다. 막과 마크의 창에만 듣습니다.

        @param key: 창의 이름
        @param is_excluded: 빼면 True
        """
        ...

    def set_panels_on_top(self, is_on_top: bool) -> None:
        """
        판의 창을 늘 다른 창 위에 둘지를 바꿉니다. 이미 만든 창에도 입힙니다(UX-01).

        @param is_on_top: 늘 위에 두면 True
        """
        ...

    def destroy(self, key: str) -> None:
        """창을 닫습니다."""
        ...


class WindowHost(Protocol):
    """창을 그리는 도구의 실행 고리."""

    def run(self, work: Callable[[WindowBackend], None]) -> None:
        """
        주 스레드에서 창의 실행 고리를 돌리고, 다른 스레드에서 `work`를 부릅니다. `work`가 끝나면 돌아옵니다.

        @param work: 창을 맞추는 일. 창을 그리는 도구를 받습니다.
        """
        ...
