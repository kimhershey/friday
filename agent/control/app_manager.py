"""
@file app_manager.py
@description PC 제어와 조회(HST-CTL-02) — 프로그램을 이름으로 찾아 실행하고, 맨 앞으로 가져오고, 닫습니다(PC-01).
@module agent.control.app_manager

운영체제를 다루는 일은 `AppController`에 맡기고, 여기서는 이름을 맞추고 무엇을 할지 정합니다.
- 맞는 프로그램이 여럿이면 고르지 않고 후보를 돌려줍니다.
- 닫기는 창에 닫으라고 알리는 것이 기본입니다. 프로그램이 저장할지 물으면 창이 남고, 남았다고 알립니다.
- 강제 종료는 따로 말했을 때만 하고, 시스템 프로세스와 프라이데이 자신은 끝내지 않습니다.
- 창 배치(PC-07)는 이름을 주지 않으면 지금 쓰는 창에 합니다. 프로그램의 창이 여럿이면 창의 제목에 든 말로
  그 가운데 하나를 고르고, 말이 없으면 그 프로그램의 맨 앞의 창에 하고 다른 창의 제목을 알려 줍니다.
  자리의 셈은 `window_layout`에 있습니다.
"""

import asyncio
import os
import time
from collections.abc import Callable
from functools import partial

from agent.control.app_names import best_matches, fold_name
from agent.control.ports import (
    AppController,
    AppWindow,
    ControlError,
    InstalledApp,
    WindowShowState,
)
from agent.control.window_layout import (
    area_index,
    carried_rect,
    centered_rect,
    is_snap,
    snap_rect,
)
from shared.protocol.host_control import (
    AppActionData,
    AppActionStatus,
    AppCloseArguments,
    AppListArguments,
    AppListData,
    AppNameArguments,
    AppRunningData,
    ControlErrorCode,
    NoArguments,
    RunningApp,
    ScreenRect,
    WindowArrangeArguments,
    WindowPlacement,
)

# 설치 목록을 다시 모으는 간격(초).
DEFAULT_REFRESH_SECONDS = 300.0
# 닫으라고 알린 뒤 창이 사라지기를 기다리는 시간(초)과 살펴보는 간격.
DEFAULT_CLOSE_WAIT_SECONDS = 3.0
_CLOSE_POLL_SECONDS = 0.2
# 실행한 뒤 프로그램의 창이 뜨기를 기다리는 시간(초)과 살펴보는 간격.
# 창이 뜨면 바로 멈추므로, 다 기다리는 것은 창이 없거나 늦게 뜨는 프로그램뿐입니다.
DEFAULT_LAUNCH_WAIT_SECONDS = 5.0
_LAUNCH_POLL_SECONDS = 0.2
_MAX_CANDIDATES = 8
# 강제로 끝내지 않는 프로세스(확장자 없이, 소문자). 끝내면 Windows가 멈추거나 화면이 사라집니다.
_PROTECTED_PROCESSES = frozenset(
    {
        "system",
        "smss",
        "csrss",
        "wininit",
        "winlogon",
        "services",
        "lsass",
        "svchost",
        "dwm",
        "explorer",
        "sihost",
        "fontdrvhost",
    }
)
_PROTECTED = "시스템 프로세스와 프라이데이 자신은 강제로 끝내지 않습니다: {name}"
_FAILED = "프로그램을 다루지 못했습니다: {reason}"
_ONE_MONITOR = "모니터가 하나라 옮길 곳이 없습니다."
_NO_SUCH_MONITOR = "모니터가 {count}개라 {number}번 모니터는 없습니다."
# 모니터를 옮기는 배치와, 지금 모니터의 차례와 모니터의 수로 옮겨 갈 차례를 셈하는 법.
_MONITOR_STEPS: dict[WindowPlacement, int] = {
    WindowPlacement.NEXT_MONITOR: 1,
    WindowPlacement.PREVIOUS_MONITOR: -1,
}
_NO_MONITOR = "모니터의 자리를 알아내지 못했습니다."
_SHOW_STATES = {
    WindowPlacement.MINIMIZE: WindowShowState.MINIMIZED,
    WindowPlacement.MAXIMIZE: WindowShowState.MAXIMIZED,
    WindowPlacement.RESTORE: WindowShowState.NORMAL,
}


def _candidates(names: list[str]) -> list[str]:
    return names[:_MAX_CANDIDATES]


def _pick_by_title(
    windows: list[AppWindow], words: str, *, among_all: bool
) -> tuple[AppWindow, list[AppWindow]] | AppActionData:
    """
    창의 제목에 든 말로 창 하나를 고릅니다.

    @param windows: 고를 창들(앞에 있는 것부터)
    @param words: 창의 제목에 든 말
    @param among_all: 모든 프로그램의 창에서 고르는지. 그러면 같은 프로그램의 다른 창을 알리지 않습니다.
    @returns: (고른 창, 같은 프로그램의 다른 창). 맞는 창이 없으면 NOT_FOUND(모든 창에서) 또는 창들의
        제목을 후보로 한 WHICH_WINDOW(한 프로그램에서), 여럿이면 맞는 창들의 제목을 후보로 한 WHICH_WINDOW
    """
    titles = [window.title for window in windows]
    matched = best_matches(words, titles)
    if len(matched) == 1:
        chosen = windows[matched[0]]
        others = [] if among_all else [window for window in windows if window is not chosen]
        return chosen, others
    if not matched and among_all:
        return AppActionData(status=AppActionStatus.NOT_FOUND)
    candidates = [titles[index] for index in matched] if matched else titles
    return AppActionData(status=AppActionStatus.WHICH_WINDOW, candidates=_candidates(candidates))


class AppManager:
    """프로그램을 이름으로 찾아 실행하고, 전환하고, 닫는 일을 맡습니다."""

    def __init__(
        self,
        controller: AppController,
        *,
        refresh_seconds: float = DEFAULT_REFRESH_SECONDS,
        close_wait_seconds: float = DEFAULT_CLOSE_WAIT_SECONDS,
        launch_wait_seconds: float = DEFAULT_LAUNCH_WAIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        own_pid: int | None = None,
    ) -> None:
        """
        @param controller: 프로그램과 창을 운영체제에서 다루는 구현
        @param refresh_seconds: 설치 목록을 다시 모으는 간격(초)
        @param close_wait_seconds: 닫으라고 알린 뒤 창이 사라지기를 기다리는 시간(초)
        @param launch_wait_seconds: 실행한 뒤 프로그램의 창이 뜨기를 기다리는 시간(초)
        @param clock: 지금 시각을 초로 내주는 함수
        @param own_pid: 호스트 에이전트 자신의 프로세스 번호. 비우면 지금 프로세스
        """
        self._controller = controller
        self._refresh_seconds = refresh_seconds
        self._close_wait_seconds = close_wait_seconds
        self._launch_wait_seconds = launch_wait_seconds
        self._clock = clock
        self._own_pid = own_pid if own_pid is not None else os.getpid()
        self._installed: list[InstalledApp] = []
        self._collected_at: float | None = None

    # ── 설치 목록 ─────────────────────────────────────────────

    async def _call[ResultT](self, work: Callable[[], ResultT]) -> ResultT:
        """운영체제를 다루는 일을 다른 스레드에서 하고, 오류를 사람이 읽는 까닭으로 옮깁니다."""
        try:
            return await asyncio.to_thread(work)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise ControlError(ControlErrorCode.FAILED, _FAILED.format(reason=reason)) from error

    async def _catalog(self, *, fresh: bool = False) -> list[InstalledApp]:
        """설치 목록을 내줍니다. 오래됐거나 새로 모으라고 하면 다시 모읍니다."""
        now = self._clock()
        is_stale = self._collected_at is None or now - self._collected_at >= self._refresh_seconds
        if fresh or is_stale:
            self._installed = sorted(
                await self._call(self._controller.installed), key=lambda app: fold_name(app.name)
            )
            self._collected_at = now
        return self._installed

    async def list_installed(self, arguments: AppListArguments) -> AppListData:
        """설치된 프로그램의 이름을 알려 줍니다(PC-01의 자동 수집한 설치 목록)."""
        names = list(dict.fromkeys(app.name for app in await self._catalog()))
        if arguments.query:
            wanted = fold_name(arguments.query)
            matched = set(best_matches(arguments.query, names))
            names = [
                name
                for index, name in enumerate(names)
                if index in matched or wanted in fold_name(name)
            ]
        return AppListData(names=names[: arguments.limit], total=len(names))

    # ── 실행 ─────────────────────────────────────────────────

    async def launch(self, arguments: AppNameArguments) -> AppActionData:
        """
        이름에 맞는 프로그램을 실행하고, 그 창이 뜨면 맨 앞으로 가져옵니다.

        실행은 바로 돌아오고 창은 조금 뒤에 뜹니다. 기다리지 않으면 "메모장을 열어 테스트라고 써"처럼
        이어지는 일(글 적기, 화면 조작)이 아직 앞에 있는 다른 창에 가 버립니다. 그래서 창이 뜨기를 기다려
        앞으로 가져오고, 결과에 그 창의 제목을 적어 다음 일이 어느 창에 할지 알게 합니다.
        창을 확인하지 못했으면 실행만 했다고 알립니다(창의 제목 없이).

        `reuses_running`이면 그 프로그램이 이미 떠 있을 때 새로 실행하지 않고 그 창을 앞으로 가져옵니다.
        "메모장에 적어 줘"마다 메모장이 하나씩 더 열리는 일을 막습니다.
        """
        if arguments.reuses_running:
            reused = await self._reuse_running(arguments.name)
            if reused is not None:
                return reused
        installed = await self._catalog()
        found = best_matches(arguments.name, [app.name for app in installed])
        if not found:
            # 방금 설치한 프로그램일 수 있어 목록을 새로 모아 한 번 더 찾습니다.
            installed = await self._catalog(fresh=True)
            found = best_matches(arguments.name, [app.name for app in installed])
        if not found:
            return AppActionData(status=AppActionStatus.NOT_FOUND)
        if len(found) > 1:
            names = [installed[index].name for index in found]
            return AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=_candidates(names))

        app = installed[found[0]]
        before = await self._call(self._controller.windows)
        await self._call(partial(self._controller.launch, app))
        window = await self._wait_for_window(before, arguments.name)
        if window is None:
            return AppActionData(status=AppActionStatus.DONE, name=app.name)
        if not window.is_foreground:
            is_focused = await self._call(partial(self._controller.focus, window))
            if not is_focused:
                return AppActionData(status=AppActionStatus.DONE, name=app.name)
        rect = await self._call(partial(self._controller.frame, window))
        return AppActionData(
            status=AppActionStatus.DONE,
            name=app.name,
            window_count=1,
            rect=rect,
            window_title=window.title or None,
        )

    async def _reuse_running(self, spoken: str) -> AppActionData | None:
        """
        말한 이름의 프로그램이 이미 떠 있으면 그 창(가장 앞의 것)을 앞으로 가져옵니다.

        @param spoken: 사용자가 말한 프로그램의 이름
        @returns: 앞으로 가져온 결과. 떠 있지 않거나, 맞는 프로그램이 여럿이거나, 가져오지 못했으면 None
            (그러면 평소대로 새로 실행합니다)
        """
        found, groups = await self._find_running(spoken)
        if len(found) != 1:
            return None
        window = groups[found[0]][0]
        if window.pid == self._own_pid:
            return None
        # 뒤에 있는 창이면 앞으로 가져옵니다. 가져오지 못하면 평소대로 새로 실행하게 둡니다.
        is_in_front = window.is_foreground or await self._call(
            partial(self._controller.focus, window)
        )
        if not is_in_front:
            return None
        rect = await self._call(partial(self._controller.frame, window))
        return AppActionData(
            status=AppActionStatus.DONE,
            name=found[0],
            window_count=1,
            rect=rect,
            window_title=window.title or None,
            was_running=True,
        )

    async def _wait_for_window(self, before: list[AppWindow], spoken: str) -> AppWindow | None:
        """
        방금 실행한 프로그램의 창을 기다립니다.

        새로 뜬 창이 있으면 그 창을 내줍니다. 이미 떠 있던 창에 탭으로 열리는 프로그램(Windows 11의
        메모장)은 새 창이 없으므로, 그 프로그램의 창이 맨 앞으로 바뀌었으면 그 창을 내줍니다. 기다려도
        둘 다 아니면, 이름에 맞는 실행 중인 창이 하나뿐일 때 그 창을 내줍니다.

        @param before: 실행하기 전에 떠 있던 창
        @param spoken: 사용자가 말한 프로그램의 이름
        @returns: 그 프로그램의 창. 알아내지 못했으면 None
        """
        known = {window.handle for window in before}
        front_before = next((window.handle for window in before if window.is_foreground), None)
        deadline = self._clock() + self._launch_wait_seconds
        while True:
            windows = await self._call(self._controller.windows)
            fresh = [window for window in windows if window.handle not in known]
            new = next((window for window in fresh if window.pid != self._own_pid), None)
            if new is not None:
                return new
            front = next((window for window in windows if window.is_foreground), None)
            if (
                front is not None
                and front.handle != front_before
                and best_matches(spoken, [front.app_name, front.title])
            ):
                return front
            if self._clock() >= deadline:
                break
            await asyncio.sleep(_LAUNCH_POLL_SECONDS)
        found, groups = await self._find_running(spoken)
        return groups[found[0]][0] if len(found) == 1 else None

    # ── 실행 중인 프로그램 ─────────────────────────────────────

    async def _groups(self) -> dict[str, list[AppWindow]]:
        """떠 있는 창을 프로그램별로 묶습니다. 앞에 있는 창과 프로그램이 먼저 옵니다."""
        groups: dict[str, list[AppWindow]] = {}
        for window in await self._call(self._controller.windows):
            groups.setdefault(window.app_name, []).append(window)
        return groups

    async def running(self, _arguments: NoArguments) -> AppRunningData:
        """창이 있는 실행 중인 프로그램을 알려 줍니다."""
        apps = [
            RunningApp(
                name=name,
                title=windows[0].title,
                window_count=len(windows),
                is_foreground=any(window.is_foreground for window in windows),
                window_titles=[window.title for window in windows] if len(windows) > 1 else [],
            )
            for name, windows in (await self._groups()).items()
        ]
        return AppRunningData(apps=apps)

    async def _find_running(self, spoken: str) -> tuple[list[str], dict[str, list[AppWindow]]]:
        """
        말한 이름에 맞는 실행 중인 프로그램을 찾습니다. 프로그램의 이름으로 먼저, 없으면 창의 제목으로 찾습니다.

        @returns: (맞는 프로그램의 이름들, 프로그램별 창)
        """
        groups = await self._groups()
        names = list(groups)
        found = [names[index] for index in best_matches(spoken, names)]
        if found:
            return found, groups
        titles = [windows[0].title for windows in groups.values()]
        return [names[index] for index in best_matches(spoken, titles)], groups

    async def focus(self, arguments: AppNameArguments) -> AppActionData:
        """이름에 맞는 실행 중인 프로그램의 창을 맨 앞으로 가져옵니다."""
        found, groups = await self._find_running(arguments.name)
        if not found:
            return AppActionData(status=AppActionStatus.NOT_FOUND)
        if len(found) > 1:
            return AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=_candidates(found))

        window = groups[found[0]][0]
        is_focused = await self._call(partial(self._controller.focus, window))
        if not is_focused:
            reason = "Windows가 창을 앞으로 가져오게 두지 않았습니다."
            raise ControlError(ControlErrorCode.FAILED, _FAILED.format(reason=reason))
        rect = await self._call(partial(self._controller.frame, window))
        return AppActionData(
            status=AppActionStatus.DONE,
            name=found[0],
            window_count=1,
            rect=rect,
            window_title=window.title or None,
        )

    # ── 닫기 ─────────────────────────────────────────────────

    def _guard_kill(self, name: str, windows: list[AppWindow]) -> None:
        """강제로 끝내면 안 되는 프로세스면 거부합니다."""
        is_protected = fold_name(name) in _PROTECTED_PROCESSES
        is_own = any(window.pid == self._own_pid for window in windows)
        cannot_kill = any(not window.can_kill for window in windows)
        if is_protected or is_own or cannot_kill:
            raise ControlError(ControlErrorCode.FAILED, _PROTECTED.format(name=name))

    async def _remaining(self, name: str) -> int:
        """그 프로그램의 창이 몇 개 남았는지 봅니다."""
        return len((await self._groups()).get(name, []))

    async def close(self, arguments: AppCloseArguments) -> AppActionData:
        """이름에 맞는 실행 중인 프로그램을 닫습니다. 강제 종료는 따로 말했을 때만 합니다."""
        found, groups = await self._find_running(arguments.name)
        if not found:
            return AppActionData(status=AppActionStatus.NOT_FOUND)
        if len(found) > 1:
            return AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=_candidates(found))
        name = found[0]
        windows = groups[name]

        # 1) 강제 종료: 저장을 묻지 않고 프로세스를 끝냅니다.
        if arguments.force:
            self._guard_kill(name, windows)
            for pid in dict.fromkeys(window.pid for window in windows):
                await self._call(partial(self._controller.kill, pid))
            return AppActionData(status=AppActionStatus.DONE, name=name, window_count=len(windows))

        # 2) 보통의 닫기: 창마다 닫으라고 알리고, 사라지는지 잠깐 지켜봅니다.
        for window in windows:
            await self._call(partial(self._controller.request_close, window))
        deadline = self._clock() + self._close_wait_seconds
        remaining = await self._remaining(name)
        while remaining and self._clock() < deadline:
            await asyncio.sleep(_CLOSE_POLL_SECONDS)
            remaining = await self._remaining(name)
        if remaining:
            # 저장할지 묻는 창이 떠 있을 수 있습니다. 강제로 끝내지 않고 남았다고 알립니다.
            return AppActionData(
                status=AppActionStatus.STILL_OPEN, name=name, window_count=remaining
            )
        return AppActionData(status=AppActionStatus.DONE, name=name, window_count=len(windows))

    # ── 창 배치 ───────────────────────────────────────────────

    async def _target_window(
        self, spoken: str | None, words: str | None
    ) -> tuple[AppWindow, list[AppWindow]] | AppActionData:
        """
        배치할 창을 찾습니다.

        - 이름도 제목의 말도 없으면 지금 맨 앞의 창입니다.
        - 이름 없이 제목의 말만 있으면 모든 창의 제목에서 찾습니다.
        - 프로그램의 창이 여럿이면 제목의 말로 고르고, 말이 없으면 그 프로그램의 맨 앞의 창입니다.

        @param spoken: 사용자가 말한 프로그램의 이름
        @param words: 창의 제목에 든 말
        @returns: (찾은 창, 같은 프로그램의 다른 창). 없거나 여럿이면 그 사정을 적은 결과
        """
        if spoken is None:
            windows = await self._call(self._controller.windows)
            if words is not None:
                picked = _pick_by_title(windows, words, among_all=True)
                is_missing = isinstance(picked, AppActionData) and (
                    picked.status is AppActionStatus.NOT_FOUND
                )
                # 제목에 없으면 프로그램의 이름으로 적은 것으로 봅니다("크롬"을 창의 제목 칸에 적은 경우).
                return await self._target_window(words, None) if is_missing else picked
            front = next((window for window in windows if window.is_foreground), None)
            if front is None:
                return AppActionData(status=AppActionStatus.NOT_FOUND)
            return front, []
        found, groups = await self._find_running(spoken)
        if not found:
            return AppActionData(status=AppActionStatus.NOT_FOUND)
        if len(found) > 1:
            return AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=_candidates(found))
        windows = groups[found[0]]
        if len(windows) > 1 and words is not None:
            return _pick_by_title(windows, words, among_all=False)
        return windows[0], windows[1:]

    async def _areas(self) -> list[ScreenRect]:
        areas = await self._call(self._controller.work_areas)
        if not areas:
            raise ControlError(ControlErrorCode.FAILED, _NO_MONITOR)
        return areas

    async def _set_state(self, window: AppWindow, state: WindowShowState) -> None:
        await self._call(partial(self._controller.set_show_state, window, state))

    async def _restored_frame(self, window: AppWindow) -> tuple[WindowShowState, ScreenRect]:
        """
        최소화하거나 최대화한 창은 옮길 수 없어 먼저 보통 크기로 되돌리고, 그 자리를 읽습니다.

        @returns: (되돌리기 전의 상태, 보통 크기의 자리)
        """
        state = await self._call(partial(self._controller.show_state, window))
        if state is not WindowShowState.NORMAL:
            await self._set_state(window, WindowShowState.NORMAL)
        frame = await self._call(partial(self._controller.frame, window))
        return state, frame

    async def _place_on_monitor(self, window: AppWindow, placement: WindowPlacement) -> None:
        """창을 그 창이 있는 모니터의 반이나 사분의 일에 붙이거나 가운데로 옮깁니다."""
        _, frame = await self._restored_frame(window)
        areas = await self._areas()
        area = areas[area_index(frame, areas)]
        rect = centered_rect(frame, area) if placement is WindowPlacement.CENTER else None
        if rect is None:
            rect = snap_rect(placement, area)
        await self._call(partial(self._controller.move, window, rect))

    async def _carry(self, window: AppWindow, arguments: WindowArrangeArguments) -> int:
        """
        창을 다른 모니터로 옮깁니다. 최대화한 창은 옮긴 뒤 다시 최대화합니다.

        @returns: 옮겨 간 모니터의 번호(1이 주 모니터)
        @raises ControlError: 모니터가 하나뿐이거나, 고른 번호의 모니터가 없을 때
        """
        areas = await self._areas()
        number = None if arguments.placement in _MONITOR_STEPS else arguments.monitor
        if number is not None and number > len(areas):
            reason = _NO_SUCH_MONITOR.format(count=len(areas), number=number)
            raise ControlError(ControlErrorCode.FAILED, reason)
        if number is None and len(areas) < 2:
            raise ControlError(ControlErrorCode.FAILED, _ONE_MONITOR)

        state, frame = await self._restored_frame(window)
        current = area_index(frame, areas)
        if number is not None:
            target = number - 1
        else:
            target = (current + _MONITOR_STEPS[arguments.placement]) % len(areas)
        if target != current:
            moved = carried_rect(frame, areas[current], areas[target])
            await self._call(partial(self._controller.move, window, moved))
        if state is WindowShowState.MAXIMIZED:
            await self._set_state(window, WindowShowState.MAXIMIZED)
        return target + 1

    async def arrange(self, arguments: WindowArrangeArguments) -> AppActionData:
        """창을 최소화, 최대화하거나 화면의 한쪽에 붙이거나 다른 모니터로 옮깁니다(PC-07)."""
        placement = arguments.placement

        # 1) 모든 창 내리기: 창을 고르지 않습니다.
        if placement is WindowPlacement.MINIMIZE_ALL:
            windows = await self._call(self._controller.windows)
            for window in windows:
                await self._set_state(window, WindowShowState.MINIMIZED)
            return AppActionData(status=AppActionStatus.DONE, window_count=len(windows))

        # 2) 배치할 창을 찾습니다.
        chosen = await self._target_window(arguments.name, arguments.window)
        if isinstance(chosen, AppActionData):
            return chosen
        target, others = chosen
        other_titles = [window.title for window in others][:_MAX_CANDIDATES]

        # 3) 배치합니다. 모니터의 번호가 있으면 그 모니터로 먼저 옮기고, 거기서 배치대로 둡니다.
        monitor: int | None = None
        moves_monitor = placement in _MONITOR_STEPS or placement is WindowPlacement.MONITOR
        if moves_monitor or arguments.monitor is not None:
            monitor = await self._carry(target, arguments)
        if placement in _SHOW_STATES:
            await self._set_state(target, _SHOW_STATES[placement])
        elif is_snap(placement) or placement is WindowPlacement.CENTER:
            await self._place_on_monitor(target, placement)

        # 4) 내린 창이 아니면 보이게 앞으로 가져옵니다. Windows가 막아도 배치는 된 것입니다.
        if placement is WindowPlacement.MINIMIZE:
            return AppActionData(
                status=AppActionStatus.DONE,
                name=target.app_name,
                window_count=1,
                window_title=target.title or None,
                other_windows=other_titles,
            )
        await self._call(partial(self._controller.focus, target))
        rect = await self._call(partial(self._controller.frame, target))
        return AppActionData(
            status=AppActionStatus.DONE,
            name=target.app_name,
            window_count=1,
            rect=rect,
            window_title=target.title or None,
            other_windows=other_titles,
            monitor=monitor,
        )
