"""
@file test_app_manager.py
@description 프로그램 관리(HST-CTL-02)가 이름으로 찾아 실행하고, 전환하고, 닫는지와 강제 종료의 규칙을 확인합니다(PC-01).
@module agent.tests.test_app_manager

운영체제 노릇은 가짜 구현이 합니다. 실제 프로그램은 건드리지 않습니다.
"""

import pytest

from agent.control.app_manager import AppManager
from agent.control.ports import AppWindow, ControlError, InstalledApp, WindowShowState
from agent.tests.app_fakes import PRIMARY_AREA, SECOND_AREA, START_FRAME, FakeDesktop
from shared.protocol.host_control import (
    AppActionStatus,
    AppCloseArguments,
    AppListArguments,
    AppNameArguments,
    ControlErrorCode,
    NoArguments,
    ScreenRect,
    WindowArrangeArguments,
    WindowPlacement,
)

_OWN_PID = 4242


class _Clock:
    """테스트가 돌리는 시계. 볼 때마다 조금씩 흘러, 기다리는 일이 끝납니다."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        self.now += 0.05
        return self.now


@pytest.fixture
def desktop() -> FakeDesktop:
    return FakeDesktop()


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def apps(desktop: FakeDesktop, clock: _Clock) -> AppManager:
    return AppManager(
        desktop,
        refresh_seconds=300,
        close_wait_seconds=0.3,
        launch_wait_seconds=0.3,
        clock=clock,
        own_pid=_OWN_PID,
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
    apps: AppManager, desktop: FakeDesktop, clock: _Clock
) -> None:
    await apps.list_installed(AppListArguments())
    await apps.launch(AppNameArguments(name="크롬"))
    assert desktop.collected == 1

    clock.now += 301
    await apps.list_installed(AppListArguments())

    assert desktop.collected == 2


async def test_launch_finds_the_program_by_its_korean_name(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="크롬"))

    assert (result.status, result.name) == (AppActionStatus.DONE, "Google Chrome")
    assert desktop.launched == ["chrome"]


async def test_launch_brings_the_new_window_to_the_front(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.launch_opens["word"] = AppWindow(61, 600, "WINWORD.EXE", "문서1 - Word")

    result = await apps.launch(AppNameArguments(name="워드"))

    # 이어서 적는 글이 다른 창에 가지 않도록, 새 창을 앞으로 가져오고 그 제목을 알립니다.
    assert desktop.focused == [61]
    assert (result.window_count, result.window_title) == (1, "문서1 - Word")


async def test_launch_into_an_open_window_reports_that_window(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    # 메모장처럼 이미 떠 있던 창에 탭으로 열리고, 그 창이 스스로 앞으로 오는 프로그램.
    desktop.launch_fronts["notepad"] = 31

    result = await apps.launch(AppNameArguments(name="메모장"))

    assert desktop.focused == []
    assert result.window_title == "제목 없음 - 메모장"


async def test_launch_reuses_the_window_that_is_already_up_when_asked_to(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="메모장", reuses_running=True))

    # 새로 실행하지 않고, 떠 있던 메모장을 앞으로 가져옵니다.
    assert desktop.launched == []
    assert desktop.focused == [31]
    assert (result.was_running, result.window_title) == (True, "제목 없음 - 메모장")


async def test_launch_starts_the_program_when_nothing_is_up_to_reuse(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.launch_opens["steam"] = AppWindow(61, 600, "steam.exe", "Steam")
    desktop.apps.append(InstalledApp("Steam", "steam"))

    result = await apps.launch(AppNameArguments(name="스팀", reuses_running=True))

    assert desktop.launched == ["steam"]
    assert result.was_running is False


async def test_launch_without_a_window_says_only_that_it_ran(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="비주얼 스튜디오 코드"))

    assert (result.status, result.name) == (AppActionStatus.DONE, "Visual Studio Code")
    assert (result.window_count, result.window_title) == (0, None)


async def test_launch_asks_when_several_programs_fit(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.launch(AppNameArguments(name="비주얼 스튜디오"))

    assert result.status is AppActionStatus.AMBIGUOUS
    assert result.candidates == ["Visual Studio 2022", "Visual Studio Code"]
    assert desktop.launched == []


async def test_launch_looks_again_for_a_program_installed_just_now(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    await apps.list_installed(AppListArguments())
    desktop.apps.append(InstalledApp("Steam", "steam"))

    found = await apps.launch(AppNameArguments(name="스팀"))
    missing = await apps.launch(AppNameArguments(name="포토샵"))

    assert (found.status, found.name) == (AppActionStatus.DONE, "Steam")
    assert missing.status is AppActionStatus.NOT_FOUND
    assert desktop.launched == ["steam"]


async def test_launch_failure_is_reported_with_its_reason(
    apps: AppManager, desktop: FakeDesktop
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
    # 창이 여럿인 프로그램은 창마다의 제목을 알려 창 하나를 고를 수 있게 합니다.
    assert running.apps[0].window_titles == ["뉴스 - Chrome", "메일 - Chrome"]
    assert running.apps[1].window_titles == []


async def test_focus_brings_the_front_window_of_the_program(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    by_name = await apps.focus(AppNameArguments(name="워드"))
    by_title = await apps.focus(AppNameArguments(name="계산기"))

    assert (by_name.status, by_name.name) == (AppActionStatus.DONE, "WINWORD.EXE")
    assert (by_title.status, by_title.name) == (AppActionStatus.DONE, "ApplicationFrameHost.exe")
    assert desktop.focused == [21, 41]
    # 앞으로 가져온 창의 자리와 제목을 함께 알립니다(화면의 조작 중 표시에 씀).
    assert (by_name.rect, by_name.window_title) == (START_FRAME, "보고서.docx - Word")


async def test_focus_says_so_when_the_program_is_not_running(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.focus(AppNameArguments(name="스팀"))

    assert result.status is AppActionStatus.NOT_FOUND
    assert desktop.focused == []


async def test_focus_reports_when_windows_refuses(apps: AppManager, desktop: FakeDesktop) -> None:
    desktop.can_focus = False

    with pytest.raises(ControlError, match="앞으로 가져오게 두지 않았습니다"):
        await apps.focus(AppNameArguments(name="메모장"))


# ── 닫기 ─────────────────────────────────────────────────────


async def test_close_asks_every_window_of_the_program_to_close(
    apps: AppManager, desktop: FakeDesktop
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
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.stubborn = {21}

    result = await apps.close(AppCloseArguments(name="워드"))

    # 저장할지 묻는 중일 수 있습니다. 남았다고 알리고, 강제로 끝내지는 않습니다(PW-06).
    assert (result.status, result.window_count) == (AppActionStatus.STILL_OPEN, 1)
    assert desktop.killed == []


async def test_force_close_ends_the_process(apps: AppManager, desktop: FakeDesktop) -> None:
    result = await apps.close(AppCloseArguments(name="크롬", force=True))

    assert (result.status, result.window_count) == (AppActionStatus.DONE, 2)
    assert desktop.killed == [100]
    assert desktop.asked_to_close == []


@pytest.mark.parametrize("name", ["탐색기", "계산기"])
async def test_force_close_refuses_system_and_shared_processes(
    apps: AppManager, desktop: FakeDesktop, name: str
) -> None:
    with pytest.raises(ControlError, match="강제로 끝내지 않습니다"):
        await apps.close(AppCloseArguments(name=name, force=True))

    assert desktop.killed == []


async def test_force_close_refuses_friday_itself(apps: AppManager, desktop: FakeDesktop) -> None:
    desktop.open.append(AppWindow(61, _OWN_PID, "python.exe", "FRIDAY 호스트 에이전트"))

    with pytest.raises(ControlError, match="강제로 끝내지 않습니다"):
        await apps.close(AppCloseArguments(name="python", force=True))

    assert desktop.killed == []


async def test_close_says_so_when_nothing_or_several_fit(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.open.append(AppWindow(71, 700, "Code.exe", "main.py - Visual Studio Code"))
    desktop.open.append(AppWindow(72, 701, "devenv.exe", "App - Microsoft Visual Studio"))

    missing = await apps.close(AppCloseArguments(name="스팀"))
    several = await apps.close(AppCloseArguments(name="visual studio"))

    assert missing.status is AppActionStatus.NOT_FOUND
    assert several.status is AppActionStatus.AMBIGUOUS
    assert several.candidates == ["Code.exe", "devenv.exe"]
    assert desktop.asked_to_close == []


# ── 창 배치 ───────────────────────────────────────────────────


async def test_window_is_minimized_maximized_and_restored_by_name(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    seen: list[WindowShowState] = []
    results = []
    for placement in (
        WindowPlacement.MINIMIZE,
        WindowPlacement.MAXIMIZE,
        WindowPlacement.RESTORE,
    ):
        results.append(await apps.arrange(WindowArrangeArguments(name="워드", placement=placement)))
        seen.append(desktop.states[21])
    lowered, raised, restored = results

    assert seen == [
        WindowShowState.MINIMIZED,
        WindowShowState.MAXIMIZED,
        WindowShowState.NORMAL,
    ]
    assert (lowered.status, lowered.name, lowered.rect) == (
        AppActionStatus.DONE,
        "WINWORD.EXE",
        None,
    )
    # 내린 창이 아니면 보이게 앞으로 가져오고, 창의 자리를 함께 알립니다.
    assert desktop.focused == [21, 21]
    assert raised.rect == START_FRAME
    assert restored.rect == START_FRAME


async def test_without_a_name_the_window_in_use_is_arranged(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(WindowArrangeArguments(placement=WindowPlacement.LEFT))

    assert (result.status, result.name) == (AppActionStatus.DONE, "chrome.exe")
    assert desktop.moves == [(11, ScreenRect(left=0, top=0, width=960, height=1040))]
    assert result.rect == ScreenRect(left=0, top=0, width=960, height=1040)
    assert result.window_title == "뉴스 - Chrome"


async def test_window_snaps_inside_the_monitor_it_is_on(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.frames[31] = ScreenRect(left=2500, top=200, width=900, height=700)
    desktop.states[31] = WindowShowState.MAXIMIZED

    await apps.arrange(
        WindowArrangeArguments(name="메모장", placement=WindowPlacement.BOTTOM_RIGHT)
    )

    # 최대화한 창은 먼저 보통 크기로 되돌린 뒤 옮깁니다(가짜가 그렇지 않으면 실패함).
    assert desktop.states[31] is WindowShowState.NORMAL
    assert desktop.moves == [(31, ScreenRect(left=3200, top=700, width=1280, height=700))]


async def test_window_moves_to_the_next_monitor_and_stays_maximized(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.states[21] = WindowShowState.MAXIMIZED
    desktop.frames[21] = ScreenRect(left=0, top=0, width=1920, height=1040)

    there = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.NEXT_MONITOR)
    )
    back = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.NEXT_MONITOR)
    )

    assert there.rect == SECOND_AREA
    assert back.rect == PRIMARY_AREA
    assert desktop.states[21] is WindowShowState.MAXIMIZED


async def test_next_monitor_says_so_when_there_is_only_one(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.areas = [PRIMARY_AREA]

    with pytest.raises(ControlError, match="모니터가 하나라"):
        await apps.arrange(
            WindowArrangeArguments(name="워드", placement=WindowPlacement.NEXT_MONITOR)
        )

    assert desktop.moves == []


async def test_all_windows_are_minimized_to_show_the_desktop(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(WindowArrangeArguments(placement=WindowPlacement.MINIMIZE_ALL))

    assert (result.status, result.name, result.window_count) == (AppActionStatus.DONE, None, 6)
    assert set(desktop.states.values()) == {WindowShowState.MINIMIZED}
    assert len(desktop.states) == 6
    assert desktop.focused == []


async def test_arrange_says_so_when_nothing_or_several_fit(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    desktop.open = [
        AppWindow(71, 700, "Code.exe", "main.py - Visual Studio Code"),
        AppWindow(72, 701, "devenv.exe", "App - Microsoft Visual Studio"),
    ]

    no_front = await apps.arrange(WindowArrangeArguments(placement=WindowPlacement.MAXIMIZE))
    missing = await apps.arrange(
        WindowArrangeArguments(name="스팀", placement=WindowPlacement.MAXIMIZE)
    )
    several = await apps.arrange(
        WindowArrangeArguments(name="visual studio", placement=WindowPlacement.LEFT)
    )

    assert no_front.status is AppActionStatus.NOT_FOUND
    assert missing.status is AppActionStatus.NOT_FOUND
    assert (several.status, several.candidates) == (
        AppActionStatus.AMBIGUOUS,
        ["Code.exe", "devenv.exe"],
    )
    assert desktop.states == {}
    assert desktop.moves == []


# ── 창 하나하나 고르기 ─────────────────────────────────────────


async def test_one_of_several_windows_is_chosen_by_its_title(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(
        WindowArrangeArguments(name="크롬", window="메일", placement=WindowPlacement.MINIMIZE)
    )

    assert desktop.states == {12: WindowShowState.MINIMIZED}
    assert (result.status, result.window_title) == (AppActionStatus.DONE, "메일 - Chrome")
    assert result.other_windows == ["뉴스 - Chrome"]


async def test_without_a_title_the_front_window_of_the_program_is_used(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(
        WindowArrangeArguments(name="크롬", placement=WindowPlacement.MAXIMIZE)
    )

    assert desktop.states == {11: WindowShowState.MAXIMIZED}
    # 다른 창이 있다고 알려, 다른 창을 말했으면 다시 고르게 합니다.
    assert result.other_windows == ["메일 - Chrome"]


async def test_a_window_is_found_by_its_title_alone(apps: AppManager, desktop: FakeDesktop) -> None:
    result = await apps.arrange(
        WindowArrangeArguments(window="보고서", placement=WindowPlacement.RIGHT)
    )

    assert (result.name, result.window_title) == ("WINWORD.EXE", "보고서.docx - Word")
    assert desktop.moves == [(21, ScreenRect(left=960, top=0, width=960, height=1040))]
    assert result.other_windows == []


async def test_a_title_that_fits_no_window_is_not_guessed(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    in_program = await apps.arrange(
        WindowArrangeArguments(name="크롬", window="사진", placement=WindowPlacement.LEFT)
    )
    anywhere = await apps.arrange(
        WindowArrangeArguments(window="사진", placement=WindowPlacement.LEFT)
    )

    # 프로그램 안에서 맞는 창이 없으면 그 프로그램의 창들을 후보로 돌려줍니다.
    assert (in_program.status, in_program.candidates) == (
        AppActionStatus.WHICH_WINDOW,
        ["뉴스 - Chrome", "메일 - Chrome"],
    )
    assert anywhere.status is AppActionStatus.NOT_FOUND
    assert desktop.moves == []


# ── 화면 안에서 옮기기와 모니터 사이 옮기기 ─────────────────────


@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        (WindowPlacement.TOP, ScreenRect(left=0, top=0, width=1920, height=520)),
        (WindowPlacement.BOTTOM, ScreenRect(left=0, top=520, width=1920, height=520)),
        (WindowPlacement.CENTER, ScreenRect(left=560, top=220, width=800, height=600)),
    ],
)
async def test_window_moves_to_a_half_or_the_middle_of_its_monitor(
    apps: AppManager, desktop: FakeDesktop, placement: WindowPlacement, expected: ScreenRect
) -> None:
    await apps.arrange(WindowArrangeArguments(name="워드", placement=placement))

    assert desktop.moves == [(21, expected)]


async def test_window_moves_to_the_monitor_with_that_number(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    there = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.MONITOR, monitor=2)
    )
    again = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.MONITOR, monitor=2)
    )

    assert there.monitor == 2
    assert there.rect is not None and there.rect.left >= SECOND_AREA.left
    # 이미 그 모니터에 있으면 옮기지 않습니다.
    assert len(desktop.moves) == 1
    assert again.monitor == 2


async def test_a_monitor_number_that_does_not_exist_is_refused(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    with pytest.raises(ControlError, match="모니터가 2개라 3번 모니터는 없습니다"):
        await apps.arrange(
            WindowArrangeArguments(name="워드", placement=WindowPlacement.MONITOR, monitor=3)
        )

    assert desktop.moves == []
    assert desktop.states == {}


async def test_window_moves_to_the_previous_monitor(apps: AppManager, desktop: FakeDesktop) -> None:
    third = ScreenRect(left=-1920, top=0, width=1920, height=1040)
    desktop.areas = [PRIMARY_AREA, SECOND_AREA, third]

    result = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.PREVIOUS_MONITOR)
    )

    # 주 모니터(1번)의 이전은 맨 끝의 모니터입니다.
    assert result.monitor == 3
    assert desktop.moves == [(21, ScreenRect(left=-1820, top=100, width=800, height=600))]


async def test_moving_by_monitor_number_needs_the_number() -> None:
    with pytest.raises(ValueError, match="모니터의 번호가 없습니다"):
        WindowArrangeArguments(name="워드", placement=WindowPlacement.MONITOR)


async def test_window_is_carried_to_a_monitor_then_placed_there(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(
        WindowArrangeArguments(name="워드", placement=WindowPlacement.LEFT, monitor=2)
    )

    # 2번 모니터로 옮긴 뒤 그 모니터의 왼쪽 절반에 둡니다.
    assert result.monitor == 2
    assert desktop.frames[21] == ScreenRect(left=1920, top=0, width=1280, height=1400)


async def test_a_program_name_written_as_the_window_title_still_finds_it(
    apps: AppManager, desktop: FakeDesktop
) -> None:
    result = await apps.arrange(
        WindowArrangeArguments(window="워드", placement=WindowPlacement.MAXIMIZE)
    )

    assert (result.status, result.name) == (AppActionStatus.DONE, "WINWORD.EXE")
    assert desktop.states == {21: WindowShowState.MAXIMIZED}
