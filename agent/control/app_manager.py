"""
@file app_manager.py
@description PC 제어와 조회(HST-CTL-02) — 프로그램을 이름으로 찾아 실행하고, 맨 앞으로 가져오고, 닫습니다(PC-01).
@module agent.control.app_manager

운영체제를 다루는 일은 `AppController`에 맡기고, 여기서는 이름을 맞추고 무엇을 할지 정합니다.
- 맞는 프로그램이 여럿이면 고르지 않고 후보를 돌려줍니다.
- 닫기는 창에 닫으라고 알리는 것이 기본입니다. 프로그램이 저장할지 물으면 창이 남고, 남았다고 알립니다.
- 강제 종료는 따로 말했을 때만 하고, 시스템 프로세스와 프라이데이 자신은 끝내지 않습니다.
- 창 배치(PC-07)는 이름을 주지 않으면 지금 쓰는 창에 합니다. 자리의 셈은 `window_layout`에 있습니다.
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
from agent.control.window_layout import area_index, carried_rect, is_snap, snap_rect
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
_NO_MONITOR = "모니터의 자리를 알아내지 못했습니다."
_SHOW_STATES = {
    WindowPlacement.MINIMIZE: WindowShowState.MINIMIZED,
    WindowPlacement.MAXIMIZE: WindowShowState.MAXIMIZED,
    WindowPlacement.RESTORE: WindowShowState.NORMAL,
}


def _candidates(names: list[str]) -> list[str]:
    return names[:_MAX_CANDIDATES]


class AppManager:
    """프로그램을 이름으로 찾아 실행하고, 전환하고, 닫는 일을 맡습니다."""

    def __init__(
        self,
        controller: AppController,
        *,
        refresh_seconds: float = DEFAULT_REFRESH_SECONDS,
        close_wait_seconds: float = DEFAULT_CLOSE_WAIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        own_pid: int | None = None,
    ) -> None:
        """
        @param controller: 프로그램과 창을 운영체제에서 다루는 구현
        @param refresh_seconds: 설치 목록을 다시 모으는 간격(초)
        @param close_wait_seconds: 닫으라고 알린 뒤 창이 사라지기를 기다리는 시간(초)
        @param clock: 지금 시각을 초로 내주는 함수
        @param own_pid: 호스트 에이전트 자신의 프로세스 번호. 비우면 지금 프로세스
        """
        self._controller = controller
        self._refresh_seconds = refresh_seconds
        self._close_wait_seconds = close_wait_seconds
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
        """이름에 맞는 프로그램을 실행합니다."""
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
        await self._call(partial(self._controller.launch, app))
        return AppActionData(status=AppActionStatus.DONE, name=app.name)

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

    async def _target_window(self, spoken: str | None) -> AppWindow | AppActionData:
        """
        배치할 창을 찾습니다. 이름이 없으면 지금 맨 앞의 창입니다.

        @returns: 찾은 창. 없거나 여럿이면 그 사정을 적은 결과
        """
        if spoken is None:
            windows = await self._call(self._controller.windows)
            front = next((window for window in windows if window.is_foreground), None)
            return front if front is not None else AppActionData(status=AppActionStatus.NOT_FOUND)
        found, groups = await self._find_running(spoken)
        if not found:
            return AppActionData(status=AppActionStatus.NOT_FOUND)
        if len(found) > 1:
            return AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=_candidates(found))
        return groups[found[0]][0]

    async def _areas(self) -> list[ScreenRect]:
        areas = await self._call(self._controller.work_areas)
        if not areas:
            raise ControlError(ControlErrorCode.FAILED, _NO_MONITOR)
        return areas

    async def _set_state(self, window: AppWindow, state: WindowShowState) -> None:
        await self._call(partial(self._controller.set_show_state, window, state))

    async def _snap(self, window: AppWindow, placement: WindowPlacement) -> None:
        """창을 그 창이 있는 모니터의 반이나 사분의 일에 붙입니다."""
        # 최소화하거나 최대화한 창은 옮길 수 없어 먼저 보통 크기로 되돌립니다.
        state = await self._call(partial(self._controller.show_state, window))
        if state is not WindowShowState.NORMAL:
            await self._set_state(window, WindowShowState.NORMAL)
        areas = await self._areas()
        frame = await self._call(partial(self._controller.frame, window))
        area = areas[area_index(frame, areas)]
        await self._call(partial(self._controller.move, window, snap_rect(placement, area)))

    async def _carry_to_next_monitor(self, window: AppWindow) -> None:
        """창을 다음 모니터로 옮깁니다. 최대화한 창은 옮긴 뒤 다시 최대화합니다."""
        areas = await self._areas()
        if len(areas) < 2:
            raise ControlError(ControlErrorCode.FAILED, _ONE_MONITOR)
        state = await self._call(partial(self._controller.show_state, window))
        if state is not WindowShowState.NORMAL:
            await self._set_state(window, WindowShowState.NORMAL)
        frame = await self._call(partial(self._controller.frame, window))
        current = area_index(frame, areas)
        target = areas[(current + 1) % len(areas)]
        moved = carried_rect(frame, areas[current], target)
        await self._call(partial(self._controller.move, window, moved))
        if state is WindowShowState.MAXIMIZED:
            await self._set_state(window, WindowShowState.MAXIMIZED)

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
        target = await self._target_window(arguments.name)
        if isinstance(target, AppActionData):
            return target

        # 3) 배치합니다.
        if placement in _SHOW_STATES:
            await self._set_state(target, _SHOW_STATES[placement])
        elif is_snap(placement):
            await self._snap(target, placement)
        else:
            await self._carry_to_next_monitor(target)

        # 4) 내린 창이 아니면 보이게 앞으로 가져옵니다. Windows가 막아도 배치는 된 것입니다.
        if placement is WindowPlacement.MINIMIZE:
            return AppActionData(status=AppActionStatus.DONE, name=target.app_name, window_count=1)
        await self._call(partial(self._controller.focus, target))
        rect = await self._call(partial(self._controller.frame, target))
        return AppActionData(
            status=AppActionStatus.DONE,
            name=target.app_name,
            window_count=1,
            rect=rect,
            window_title=target.title or None,
        )
