"""
@file display_director.py
@description 표시 창 관리(HST-STAT-04~06) — 상태가 바뀔 때마다 떠 있어야 할 창을 다시 정해 창을 띄우는 쪽에 알립니다.
@module agent.status.display_director

상태 패널이 트레이를 고칠 때마다 `update`를 부릅니다. 모니터의 구성과 화면을 독점하는 프로그램은
간격을 두고 살핍니다(UI-11: 모니터를 꽂거나 뽑으면 1초 안에 맞춤).
"""

import logging
import time
from collections.abc import Callable

from agent.status.display_plan import DisplayInputs, arrange_monitors, is_called, plan_windows
from agent.status.ports import (
    DisplayWindow,
    DisplayWindows,
    FullscreenProbe,
    MonitorReader,
    TrayView,
)
from shared.domain.display import MarkMonitor, ScreenMode, SecondaryView
from shared.domain.voice import ListeningState
from shared.protocol.host_control import ScreenRect

logger = logging.getLogger(__name__)


class DisplayDirector:
    """떠 있어야 할 창을 정해 알리는 쪽."""

    def __init__(
        self,
        *,
        windows: DisplayWindows,
        monitors: MonitorReader,
        fullscreen: FullscreenProbe | None,
        over_fullscreen: bool,
        is_capture_excluded: bool = True,
        mark_monitor: MarkMonitor = MarkMonitor.PRIMARY,
        shows_side: bool = True,
        uses_panel_windows: bool = False,
        are_panels_on_top: bool = True,
        survey_seconds: float,
        hide_delay_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param windows: 창을 만들고 띄우고 감추는 쪽
        @param monitors: 모니터의 구성을 읽는 쪽
        @param fullscreen: 화면을 독점하는 프로그램이 앞에 있는지 보는 쪽. 볼 수 없으면 None
        @param over_fullscreen: 화면을 독점하는 프로그램 위에도 막과 마크를 띄울지
        @param is_capture_excluded: 막과 마크의 창을 화면 캡처에서 빼 두었는지. 창을 띄우는 쪽에 준 처음 값과 같아야 합니다.
        @param mark_monitor: 마크와 프라이데이 화면을 띄울 모니터
        @param shows_side: 보조 모니터의 화면을 띄울 수 있는지. 판 밖의 클릭을 넘기지 못하면 띄우지 않습니다.
        @param uses_panel_windows: 판과 기능 창을 저마다 작은 창으로 띄울지(UX-01~03)
        @param are_panels_on_top: 판의 창을 늘 다른 창 위에 두는지. 창을 띄우는 쪽에 준 처음 값과 같아야 합니다.
        @param survey_seconds: 모니터의 구성과 화면을 독점하는 프로그램을 살피는 간격
        @param hide_delay_seconds: 호출이 끝난 뒤 막과 마크의 창을 감추기까지 두는 시간. 상태 사이의 깜빡임을 막습니다.
        @param clock: 흐른 시간을 재는 시계
        """
        self._windows = windows
        self._monitor_reader = monitors
        self._fullscreen = fullscreen
        self._over_fullscreen = over_fullscreen
        self._is_capture_excluded = is_capture_excluded
        self._mark_monitor = mark_monitor
        self._shows_side = shows_side
        self._uses_panel_windows = uses_panel_windows
        self._are_panels_on_top = are_panels_on_top
        self._survey_seconds = survey_seconds
        self._hide_delay_seconds = hide_delay_seconds
        self._clock = clock
        self._monitors: tuple[ScreenRect, ...] = ()
        self._is_fullscreen_busy = False
        self._surveyed_at: float | None = None
        self._called_at: float | None = None
        self._shown: tuple[DisplayWindow, ...] | None = None
        # 판과 기능 창을 잠깐 비켜 두었는지(UX-01). 켜져 있는 동안만의 것이라 적어 두지 않습니다.
        self._are_panels_hidden = False

    @property
    def over_fullscreen(self) -> bool:
        """화면을 독점하는 프로그램 위에도 막과 마크를 띄우는지."""
        return self._over_fullscreen

    @property
    def is_capture_excluded(self) -> bool:
        """막과 마크의 창을 화면 캡처에서 빼는지."""
        return self._is_capture_excluded

    @property
    def mark_monitor(self) -> MarkMonitor:
        """마크와 프라이데이 화면을 띄울 모니터."""
        return self._mark_monitor

    @property
    def monitors(self) -> tuple[ScreenRect, ...]:
        """마지막으로 읽은 모니터들의 자리. 주 모니터가 먼저입니다. 아직 읽지 못했으면 비어 있습니다."""
        return self._monitors

    @property
    def are_panels_on_top(self) -> bool:
        """판과 기능 창을 늘 다른 창 위에 두는지(UX-01)."""
        return self._are_panels_on_top

    @property
    def are_panels_hidden(self) -> bool:
        """판과 기능 창을 잠깐 비켜 두었는지(UX-01)."""
        return self._are_panels_hidden

    def set_panels_hidden(self, are_hidden: bool) -> None:
        """
        판과 기능 창을 비켜 두거나 다시 봅니다(UX-01). 다음에 창을 정할 때부터 따릅니다.

        @param are_hidden: 비켜 두면 True
        """
        self._are_panels_hidden = are_hidden

    def blocks_automatic_screen(self) -> bool:
        """
        시키지 않은 화면(눈으로 봐야 할 내용이 생겨 여는 프라이데이 화면)을 지금 띄우면 안 되는지 봅니다(UI-12).

        @returns: 화면을 독점하는 프로그램이 앞에 있고, 그 위에 띄우지 않기로 했으면 True
        """
        if self._fullscreen is None or self._over_fullscreen:
            return False
        try:
            self._is_fullscreen_busy = self._fullscreen.is_busy()
        except Exception:
            logger.exception("화면을 독점하는 프로그램이 있는지 살피지 못했습니다")
        return self._is_fullscreen_busy

    def set_over_fullscreen(self, over_fullscreen: bool) -> None:
        """화면을 독점하는 프로그램 위에도 막과 마크를 띄울지를 바꿉니다. 다음에 창을 정할 때부터 따릅니다."""
        self._over_fullscreen = over_fullscreen

    def set_capture_excluded(self, is_excluded: bool) -> None:
        """
        막과 마크의 창을 화면 캡처에서 뺄지를 바꿉니다.

        @param is_excluded: 빼면 True
        """
        self._is_capture_excluded = is_excluded
        self._windows.set_capture_excluded(is_excluded)
        # 떠 있는 창이 같아도 주문을 다시 보내, 이미 만든 창에도 입히게 합니다.
        self._shown = None

    def set_panels_on_top(self, is_on_top: bool) -> None:
        """
        판과 기능 창을 늘 다른 창 위에 둘지를 바꿉니다(UX-01).

        @param is_on_top: 늘 위에 두면 True
        """
        self._are_panels_on_top = is_on_top
        self._windows.set_panels_on_top(is_on_top)
        # 떠 있는 창이 같아도 주문을 다시 보내, 이미 만든 창에도 입히게 합니다.
        self._shown = None

    def set_mark_monitor(self, mark_monitor: MarkMonitor) -> None:
        """마크와 프라이데이 화면을 띄울 모니터를 바꿉니다. 다음에 창을 정할 때부터 따릅니다."""
        self._mark_monitor = mark_monitor

    def start(self) -> None:
        """창을 띄울 준비를 합니다."""
        self._windows.start()

    def update(
        self,
        view: TrayView,
        listening: ListeningState | None,
        *,
        is_mode_known: bool = True,
        secondary: SecondaryView = SecondaryView.NONE,
    ) -> None:
        """
        지금의 상태에 맞는 창을 정해, 바뀌었으면 알립니다.

        @param view: 트레이에 보이는 상태와 화면 모드
        @param listening: 호스트 에이전트의 듣기 상태. 음성 대화 없이 돌면 None
        @param is_mode_known: 화면 모드를 한 번이라도 들었는지. 듣기 전에는 프라이데이 화면을 띄우지 않습니다.
        @param secondary: 보조 모니터에 띄울 것(UI-11)
        """
        now = self._clock()
        # 1) 간격이 됐으면 모니터와 화면을 독점하는 프로그램을 다시 살핍니다.
        has_surveyed = self._survey(now)

        # 2) 호출이 끝난 뒤에도 잠깐은 창을 그대로 둡니다.
        is_called_now = is_called(view.state, listening)
        if is_called_now:
            self._called_at = now
        is_lingering = (
            self._called_at is not None and now - self._called_at < self._hide_delay_seconds
        )
        # 3) 켜진 직후에는 화면 모드를 아직 모릅니다. 음성 모드로 시작하는 PC에서 화면이 잠깐 떴다 사라지지 않게,
        #    백엔드가 알리거나 사용자가 바꿀 때까지는 최소화·음성 모드로 봅니다.
        mode = view.mode if is_mode_known else ScreenMode.MINIMIZED
        inputs = DisplayInputs(
            mode=mode,
            is_called=is_called_now or is_lingering,
            monitors=arrange_monitors(self._monitors, self._mark_monitor),
            is_fullscreen_busy=self._is_fullscreen_busy,
            secondary=secondary if self._shows_side else SecondaryView.NONE,
            uses_panel_windows=self._uses_panel_windows,
            are_panels_hidden=self._are_panels_hidden,
        )
        plan = plan_windows(inputs, over_fullscreen=self._over_fullscreen)

        # 4) 바뀌었으면 알립니다. 살핀 때에는 같아도 다시 알려, 창을 띄우는 쪽이 죽었다 살아나도 맞춰지게 합니다.
        if plan == self._shown and not has_surveyed:
            return
        self._shown = plan
        self._windows.show(plan)

    def close(self) -> None:
        """창을 모두 닫습니다."""
        self._windows.close()

    def _survey(self, now: float) -> bool:
        """
        살필 때가 됐으면 모니터의 구성과 화면을 독점하는 프로그램을 읽습니다.

        @param now: 지금의 시각
        @returns: 이번에 살폈으면 True
        """
        is_due = self._surveyed_at is None or now - self._surveyed_at >= self._survey_seconds
        if not is_due:
            return False
        self._surveyed_at = now
        try:
            monitors = tuple(self._monitor_reader.monitors())
            # 읽지 못했으면(빈 목록) 앞서 읽은 구성을 그대로 씁니다.
            if monitors:
                self._monitors = monitors
            if self._fullscreen is not None:
                self._is_fullscreen_busy = self._fullscreen.is_busy()
        except Exception:
            logger.exception("모니터의 구성을 살피지 못했습니다")
        return True
