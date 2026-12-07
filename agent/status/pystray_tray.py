"""
@file pystray_tray.py
@description 상태 표시와 긴급 정지(HST-STAT-01) — Windows의 시스템 트레이에 아이콘과 메뉴를 띄웁니다(UI-14).
@module agent.status.pystray_tray

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_tray_icon`이 None을 내줌).
아이콘은 따로 띄운 스레드에서 pystray가 돌리고, 메뉴에서 고른 일은 `submit`으로 넘깁니다.
"""

import sys

from agent.status.ports import TrayIcon
from agent.status.tray_labels import TrayLabels


def build_tray_icon(labels: TrayLabels) -> TrayIcon | None:
    """
    이 운영체제에서 트레이 아이콘을 띄우는 구현을 만듭니다.

    @param labels: 풍선 글과 메뉴에 쓰는 글
    @returns: Windows면 구현, 그 밖이면 None(트레이를 띄우지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return PystrayTrayIcon(labels)
    else:
        return None


if sys.platform == "win32":
    import threading
    from collections.abc import Callable
    from typing import Any

    import pystray

    from agent.status.ports import HostCommand, Submit, TrayView
    from agent.status.tray_image import draw_tray_image
    from agent.status.tray_labels import status_line, tray_title
    from shared.domain.display import ScreenMode
    from shared.domain.voice import VoiceState

    # Windows가 아이콘을 가리는 이름.
    _ICON_NAME = "friday"
    # 아이콘을 지운 뒤 스레드가 끝나기를 기다리는 시간(초).
    _CLOSE_SECONDS = 3.0

    class PystrayTrayIcon:
        """pystray로 띄우는 트레이 아이콘."""

        def __init__(self, labels: TrayLabels) -> None:
            """
            @param labels: 풍선 글과 메뉴에 쓰는 글
            """
            self._labels = labels
            self._submit: Submit | None = None
            self._icon: Any = None
            self._thread: threading.Thread | None = None
            # 상태 패널이 알려 주기 전의 모습.
            self._view = TrayView(
                state=VoiceState.UNAVAILABLE, is_muted=False, mode=ScreenMode.MAXIMIZED
            )

        def start(self, submit: Submit) -> None:
            """아이콘을 띄웁니다."""
            self._submit = submit
            # 아이콘의 창은 만든 스레드의 메시지만 받으므로, 만들기와 돌리기를 한 스레드에서 합니다.
            self._thread = threading.Thread(target=self._run, name="friday-tray", daemon=True)
            self._thread.start()

        def show(self, view: TrayView) -> None:
            """아이콘의 그림, 풍선 글, 메뉴를 그 상태로 바꿉니다."""
            self._view = view
            icon = self._icon
            if icon is None:
                return
            self._apply(icon, view)

        def close(self) -> None:
            """아이콘을 지웁니다."""
            icon = self._icon
            thread = self._thread
            if icon is None or thread is None:
                return
            self._icon = None
            icon.stop()
            thread.join(_CLOSE_SECONDS)

        def _run(self) -> None:
            """트레이의 스레드: 아이콘을 만들어 지울 때까지 돌립니다."""
            shown = self._view
            icon = pystray.Icon(
                _ICON_NAME,
                icon=draw_tray_image(shown.state),
                title=tray_title(self._labels, shown),
                menu=self._menu(),
            )
            self._icon = icon
            # 만드는 사이에 상태가 바뀌었으면 맞춥니다.
            if self._view != shown:
                self._apply(icon, self._view)
            icon.run()

        def _apply(self, icon: Any, view: TrayView) -> None:
            icon.icon = draw_tray_image(view.state)
            icon.title = tray_title(self._labels, view)
            # 상태 줄과 음소거의 표시를 다시 만듭니다.
            icon.update_menu()

        def _menu(self) -> Any:
            labels = self._labels
            return pystray.Menu(
                # 상태 확인: 지금의 상태를 적은 줄. 누를 수 없습니다.
                pystray.MenuItem(
                    lambda _item: status_line(labels, self._view), None, enabled=False
                ),
                pystray.Menu.SEPARATOR,
                # 아이콘을 누르면 최대화 모드로 엽니다.
                pystray.MenuItem(
                    labels.open_screen, self._choose(HostCommand.OPEN_SCREEN), default=True
                ),
                pystray.MenuItem(
                    labels.mute,
                    self._choose(HostCommand.TOGGLE_MUTE),
                    checked=lambda _item: self._view.is_muted,
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(labels.quit, self._choose(HostCommand.QUIT)),
            )

        def _choose(self, command: HostCommand) -> Callable[[Any, Any], None]:
            """메뉴의 줄을 고르면 그 일을 넘기는 함수를 만듭니다."""

            def choose(_icon: Any, _item: Any) -> None:
                if self._submit is not None:
                    self._submit(command)

            return choose
