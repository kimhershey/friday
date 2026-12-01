"""
@file test_app_manager.py
@description 프로그램 관리(HST-CTL-02)가 이름으로 찾아 실행하고, 전환하고, 닫는지와 강제 종료의 규칙을 확인합니다(PC-01).
@module agent.tests.test_app_manager

운영체제 노릇은 가짜 구현이 합니다. 실제 프로그램은 건드리지 않습니다.
"""

import pytest

from agent.control.app_manager import AppManager
from agent.control.ports import AppWindow, ControlError, InstalledApp
from shared.protocol.host_control import (
    AppActionStatus,
    AppCloseArguments,
    AppListArguments,
    AppNameArguments,
    ControlErrorCode,
    NoArguments,
)

_OWN_PID = 4242


class _FakeDesktop:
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
        self.failure: OSError | None = None

    def installed(self) -> list[InstalledApp]:
        self.collected += 1
        return list(self.apps)

    def launch(self, app: InstalledApp) -> None:
        if self.failure is not None:
            raise self.failure
        self.launched.append(app.launch_id)

    def windows(self) -> list[AppWindow]:
        return list(self.open)

    def focus(self, window: AppWindow) -> bool:
        self.focused.append(window.handle)
        return self.can_focus

    def request_close(self, window: AppWindow) -> None:
        self.asked_to_close.append(window.handle)
        if window.handle not in self.stubborn:
            self.open = [other for other in self.open if other.handle != window.handle]

    def kill(self, pid: int) -> None:
        self.killed.append(pid)
        self.open = [other for other in self.open if other.pid != pid]


class _Clock:
    """테스트가 돌리는 시계. 볼 때마다 조금씩 흘러, 기다리는 일이 끝납니다."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        self.now += 0.05
        return self.now


@pytest.fixture
def desktop() -> _FakeDesktop:
    return _FakeDesktop()


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def apps(desktop: _FakeDesktop, clock: _Clock) -> AppManager:
    return AppManager(
        desktop, refresh_seconds=300, close_wait_seconds=0.3, clock=clock, own_pid=_OWN_PID
    )


# ── 설치 목록과 실행 ──────────────────────────────────────────


async def test_installed_programs_are_listed_in_order(apps: AppManager) -> None:
    listed = await apps.list_installed(AppListArguments())
    narrowed = await apps.list_installed(AppListArguments(query="비주얼 스튜디오", limit=1))

    assert listed.names == [
        "Google Chrome",
        "Visual Studio 2022",
        "Visual Studio Code",
        "Word",
        "메모장",
    ]
    assert listed.total == 5
    assert (narrowed.names, narrowed.total) == (["Visual Studio 2022"], 2)


async def test_installed_list_is_collected_again_only_when_it_is_old(
    apps: AppManager, desktop: _FakeDesktop, clock: _Clock
) -> None:
    await apps.list_installed(AppListArguments())
    await apps.launch(AppNameArguments(name="크롬"))
    assert desktop.collected == 1

    clock.now += 301
    await apps.list_installed(AppListArguments())

    assert desktop.collected == 2


async def test_launch_finds_the_program_by_its_korean_name(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="크롬"))

    assert (result.status, result.name) == (AppActionStatus.DONE, "Google Chrome")
    assert desktop.launched == ["chrome"]


async def test_launch_asks_when_several_programs_fit(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="비주얼 스튜디오"))

    assert result.status is AppActionStatus.AMBIGUOUS
    assert result.candidates == ["Visual Studio 2022", "Visual Studio Code"]
    assert desktop.launched == []


async def test_launch_looks_again_for_a_program_installed_just_now(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    await apps.list_installed(AppListArguments())
    desktop.apps.append(InstalledApp("Steam", "steam"))

    found = await apps.launch(AppNameArguments(name="스팀"))
    missing = await apps.launch(AppNameArguments(name="포토샵"))

    assert (found.status, found.name) == (AppActionStatus.DONE, "Steam")
    assert missing.status is AppActionStatus.NOT_FOUND
    assert desktop.launched == ["steam"]


async def test_launch_failure_is_reported_with_its_reason(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    desktop.failure = FileNotFoundError(2, "지정된 파일을 찾을 수 없습니다")

    with pytest.raises(ControlError, match="지정된 파일을 찾을 수 없습니다") as raised:
        await apps.launch(AppNameArguments(name="메모장"))

    assert raised.value.code is ControlErrorCode.FAILED


# ── 실행 중인 프로그램과 전환 ─────────────────────────────────


async def test_running_programs_are_grouped_by_program(apps: AppManager) -> None:
    running = await apps.running(NoArguments())

    assert [(app.name, app.window_count, app.is_foreground) for app in running.apps] == [
        ("chrome.exe", 2, True),
        ("WINWORD.EXE", 1, False),
        ("Notepad.exe", 1, False),
        ("ApplicationFrameHost.exe", 1, False),
        ("explorer.exe", 1, False),
    ]
    assert running.apps[0].title == "뉴스 - Chrome"


async def test_focus_brings_the_front_window_of_the_program(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    by_name = await apps.focus(AppNameArguments(name="워드"))
    by_title = await apps.focus(AppNameArguments(name="계산기"))

    assert (by_name.status, by_name.name) == (AppActionStatus.DONE, "WINWORD.EXE")
    assert (by_title.status, by_title.name) == (AppActionStatus.DONE, "ApplicationFrameHost.exe")
    assert desktop.focused == [21, 41]


async def test_focus_says_so_when_the_program_is_not_running(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    result = await apps.focus(AppNameArguments(name="스팀"))

    assert result.status is AppActionStatus.NOT_FOUND
    assert desktop.focused == []


async def test_focus_reports_when_windows_refuses(apps: AppManager, desktop: _FakeDesktop) -> None:
    desktop.can_focus = False

    with pytest.raises(ControlError, match="앞으로 가져오게 두지 않았습니다"):
        await apps.focus(AppNameArguments(name="메모장"))


# ── 닫기 ─────────────────────────────────────────────────────


async def test_close_asks_every_window_of_the_program_to_close(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    result = await apps.close(AppCloseArguments(name="크롬"))

    assert (result.status, result.name, result.window_count) == (
        AppActionStatus.DONE,
        "chrome.exe",
        2,
    )
    assert desktop.asked_to_close == [11, 12]
    assert desktop.killed == []


async def test_close_does_not_force_a_program_that_keeps_its_window(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    desktop.stubborn = {21}

    result = await apps.close(AppCloseArguments(name="워드"))

    # 저장할지 묻는 중일 수 있습니다. 남았다고 알리고, 강제로 끝내지는 않습니다(PW-06).
    assert (result.status, result.window_count) == (AppActionStatus.STILL_OPEN, 1)
    assert desktop.killed == []


async def test_force_close_ends_the_process(apps: AppManager, desktop: _FakeDesktop) -> None:
    result = await apps.close(AppCloseArguments(name="크롬", force=True))

    assert (result.status, result.window_count) == (AppActionStatus.DONE, 2)
    assert desktop.killed == [100]
    assert desktop.asked_to_close == []


@pytest.mark.parametrize("name", ["탐색기", "계산기"])
async def test_force_close_refuses_system_and_shared_processes(
    apps: AppManager, desktop: _FakeDesktop, name: str
) -> None:
    with pytest.raises(ControlError, match="강제로 끝내지 않습니다"):
        await apps.close(AppCloseArguments(name=name, force=True))

    assert desktop.killed == []


async def test_force_close_refuses_friday_itself(apps: AppManager, desktop: _FakeDesktop) -> None:
    desktop.open.append(AppWindow(61, _OWN_PID, "python.exe", "FRIDAY 호스트 에이전트"))

    with pytest.raises(ControlError, match="강제로 끝내지 않습니다"):
        await apps.close(AppCloseArguments(name="python", force=True))

    assert desktop.killed == []


async def test_close_says_so_when_nothing_or_several_fit(
    apps: AppManager, desktop: _FakeDesktop
) -> None:
    desktop.open.append(AppWindow(71, 700, "Code.exe", "main.py - Visual Studio Code"))
    desktop.open.append(AppWindow(72, 701, "devenv.exe", "App - Microsoft Visual Studio"))

    missing = await apps.close(AppCloseArguments(name="스팀"))
    several = await apps.close(AppCloseArguments(name="visual studio"))

    assert missing.status is AppActionStatus.NOT_FOUND
    assert several.status is AppActionStatus.AMBIGUOUS
    assert several.candidates == ["Code.exe", "devenv.exe"]
    assert desktop.asked_to_close == []
