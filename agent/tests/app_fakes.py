"""
@file app_fakes.py
@description 프로그램과 창을 다루는 테스트에서 운영체제 노릇을 하는 가짜입니다. 실제 프로그램은 건드리지 않습니다.
@module agent.tests.app_fakes
"""

from dataclasses import replace

from agent.control.ports import AppWindow, InstalledApp, WindowShowState
from shared.protocol.host_control import ScreenRect

# 주 모니터(작업 표시줄 40화소를 뺌)와 그 오른쪽의 더 큰 모니터.
PRIMARY_AREA = ScreenRect(left=0, top=0, width=1920, height=1040)
SECOND_AREA = ScreenRect(left=1920, top=0, width=2560, height=1400)
START_FRAME = ScreenRect(left=100, top=100, width=800, height=600)


class FakeDesktop:
    """설치 목록과 떠 있는 창을 흉내 내는 가짜 운영체제."""

    def __init__(self) -> None:
        self.apps = [
            InstalledApp("Google Chrome", "chrome"),
            InstalledApp("메모장", "notepad"),
            InstalledApp("Visual Studio 2022", "vs"),
            InstalledApp("Visual Studio Code", "code"),
            InstalledApp("Word", "word"),
        ]
        self.open = [
            AppWindow(11, 100, "chrome.exe", "뉴스 - Chrome", is_foreground=True),
            AppWindow(12, 100, "chrome.exe", "메일 - Chrome"),
            AppWindow(21, 200, "WINWORD.EXE", "보고서.docx - Word"),
            AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장"),
            AppWindow(41, 400, "ApplicationFrameHost.exe", "계산기", can_kill=False),
            AppWindow(51, 500, "explorer.exe", "다운로드"),
        ]
        self.collected = 0
        self.launched: list[str] = []
        self.focused: list[int] = []
        self.asked_to_close: list[int] = []
        self.killed: list[int] = []
        # 닫으라고 해도 남는 창(저장할지 묻는 프로그램).
        self.stubborn: set[int] = set()
        self.can_focus = True
        # 맨 앞의 창이 프라이데이의 판인지(대화 판에 글로 시킬 때).
        self.own_in_front = False
        self.failure: OSError | None = None
        self.areas = [PRIMARY_AREA, SECOND_AREA]
        self.states: dict[int, WindowShowState] = {}
        self.frames: dict[int, ScreenRect] = {}
        self.moves: list[tuple[int, ScreenRect]] = []
        # 실행하면 뜨는 창(실행 이름별). 뒤에서 실행하므로 맨 앞에 뜨지 않습니다.
        self.launch_opens: dict[str, AppWindow] = {}
        # 실행하면 맨 앞으로 오는 이미 떠 있던 창(탭으로 열리는 프로그램).
        self.launch_fronts: dict[str, int] = {}

    def installed(self) -> list[InstalledApp]:
        self.collected += 1
        return list(self.apps)

    def launch(self, app: InstalledApp) -> None:
        if self.failure is not None:
            raise self.failure
        self.launched.append(app.launch_id)
        if app.launch_id in self.launch_opens:
            self.open.append(self.launch_opens[app.launch_id])
        if app.launch_id in self.launch_fronts:
            handle = self.launch_fronts[app.launch_id]
            self.open = [
                replace(window, is_foreground=window.handle == handle) for window in self.open
            ]

    def windows(self) -> list[AppWindow]:
        return list(self.open)

    def is_own_foreground(self) -> bool:
        return self.own_in_front

    def focus(self, window: AppWindow) -> bool:
        self.focused.append(window.handle)
        if self.can_focus:
            self.open = [
                replace(other, is_foreground=other.handle == window.handle) for other in self.open
            ]
        return self.can_focus

    def request_close(self, window: AppWindow) -> None:
        self.asked_to_close.append(window.handle)
        if window.handle not in self.stubborn:
            self.open = [other for other in self.open if other.handle != window.handle]

    def kill(self, pid: int) -> None:
        self.killed.append(pid)
        self.open = [other for other in self.open if other.pid != pid]

    def show_state(self, window: AppWindow) -> WindowShowState:
        return self.states.get(window.handle, WindowShowState.NORMAL)

    def set_show_state(self, window: AppWindow, state: WindowShowState) -> None:
        self.states[window.handle] = state

    def frame(self, window: AppWindow) -> ScreenRect:
        return self.frames.get(window.handle, START_FRAME)

    def move(self, window: AppWindow, rect: ScreenRect) -> None:
        if self.show_state(window) is not WindowShowState.NORMAL:
            raise AssertionError("보통 크기가 아닌 창을 옮겼습니다.")
        self.moves.append((window.handle, rect))
        self.frames[window.handle] = rect

    def work_areas(self) -> list[ScreenRect]:
        return list(self.areas)
