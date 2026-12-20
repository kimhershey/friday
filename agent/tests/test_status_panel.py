"""
@file test_status_panel.py
@description 상태 표시와 긴급 정지(HST-STAT-01~03) — 트레이에 보일 상태를 정하는 규칙과, 트레이와 단축키로 시킨 일을 가짜 장치로 확인합니다.
@module agent.tests.test_status_panel
"""

import asyncio
import logging
import threading
from collections.abc import AsyncIterator

import pytest
from pydantic import BaseModel, SecretStr

from agent.control.input_exit import ACTOR_SCREEN_CONTROL, InputBusyError, InputExit
from agent.control.ports import ControlError
from agent.link.ports import LinkChannel
from agent.settings import AgentSettings
from agent.status.assembly import (
    StatusDevices,
    build_display_director,
    build_status_panel,
    hotkey_keys,
)
from agent.status.display_director import DisplayDirector
from agent.status.hotkey_control import HotkeyControl
from agent.status.ports import HostCommand, Submit, TrayView, WindowKind
from agent.status.status_board import StatusBoard, resolve_tray_state
from agent.status.status_panel import RequestQuit, StatusPanel
from agent.tests.display_fakes import FakeFullscreen, FakeMonitors, FakeWindows
from agent.tests.input_fakes import FakeInputDevice
from agent.tests.voice_fakes import FakeLink, until
from shared.config.settings import (
    AgentAudioSettings,
    AgentBackendLinkSettings,
    AgentDisplaySettings,
    AgentPowerSettings,
    AgentScreenSettings,
    AgentStatusSettings,
    AgentVoiceSettings,
    AgentWakeSettings,
    AlarmSettings,
    AppSettings,
    BackendEndpointSettings,
    LoggingSettings,
    SchedulerAgentLinkSettings,
    ScreenAccessSettings,
    WebEndpointSettings,
)
from shared.domain.display import ScreenMode, SecondaryView
from shared.domain.voice import ListeningState, VoiceState
from shared.protocol.envelope import Envelope
from shared.protocol.host_control import ControlErrorCode, NoArguments, ScreenRect
from shared.protocol.host_hotkeys import HotkeyAction, HotkeysSetArguments
from shared.protocol.host_input import PointerButton
from shared.protocol.host_link import (
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    KIND_VOICE_STATE,
    KIND_VOICE_STOP,
    DisplayMode,
    VoiceStateNotice,
)
from shared.protocol.router import MessageRouter


class _Voice:
    """음소거와 정지를 기억하는 가짜 음성 대화."""

    def __init__(self) -> None:
        self.listening_state = ListeningState.STANDBY
        self.calls = 0
        self.stops = 0

    async def set_muted(self, is_muted: bool) -> None:
        self.listening_state = ListeningState.MUTED if is_muted else ListeningState.STANDBY

    async def call(self) -> None:
        self.calls += 1

    async def emergency_stop(self) -> None:
        self.stops += 1


class _Tray:
    """보인 상태를 기억하는 가짜 트레이 아이콘."""

    def __init__(self) -> None:
        self.submit: Submit | None = None
        self.views: list[TrayView] = []
        self.is_closed = False

    def start(self, submit: Submit) -> None:
        self.submit = submit

    def show(self, view: TrayView) -> None:
        self.views.append(view)

    def close(self) -> None:
        self.is_closed = True


class _Hotkeys:
    """등록한 키를 기억하는 가짜 단축키. `taken`에 든 키는 다른 프로그램이 쓰는 것으로 봅니다."""

    def __init__(self, taken: frozenset[str] = frozenset()) -> None:
        self.submit: Submit | None = None
        self.taken = taken
        self.registered: dict[HostCommand, str] = {}
        self.is_closed = False

    def start(self, submit: Submit) -> None:
        self.submit = submit

    def register(self, command: HostCommand, keys: str) -> bool:
        if keys in self.taken:
            return False
        self.registered[command] = keys
        return True

    def unregister(self, command: HostCommand) -> None:
        self.registered.pop(command, None)

    def close(self) -> None:
        self.is_closed = True


class _NoChannel:
    async def receive_text(self) -> str:
        raise NotImplementedError

    async def send_text(self, text: str) -> None:
        raise NotImplementedError


_SETTINGS = AgentStatusSettings(_env_file=None, refresh_seconds=0.01, stop_block_seconds=5)


def _panel(
    link: FakeLink,
    *,
    voice: _Voice | None,
    tray: _Tray | None = None,
    hotkeys: _Hotkeys | None = None,
    input_exit: InputExit | None = None,
    request_quit: RequestQuit | None = None,
    display: DisplayDirector | None = None,
) -> StatusPanel:
    return build_status_panel(
        _SETTINGS,
        link=link,
        devices=StatusDevices(tray=tray, hotkeys=hotkeys),
        voice=voice,
        input_exit=input_exit,
        request_quit=request_quit,
        display=display,
    )


async def _deliver(panel: StatusPanel, kind: str, payload: BaseModel) -> None:
    """백엔드가 보낸 것처럼 메시지 하나를 처리기에 넘깁니다."""
    router: MessageRouter[LinkChannel] = MessageRouter()
    panel.register_handlers(router)
    envelope = Envelope.decode(Envelope.wrap(kind, payload).encode())
    await router.dispatch(envelope, _NoChannel())


@pytest.mark.parametrize(
    ("is_connected", "reported", "listening", "expected"),
    [
        # 음소거는 백엔드가 없어도 그대로 보입니다.
        (False, None, ListeningState.MUTED, VoiceState.MUTED),
        (True, VoiceState.THINKING, ListeningState.MUTED, VoiceState.MUTED),
        # 백엔드와 끊기면 쓸 수 없는 상태입니다.
        (False, VoiceState.SPEAKING, ListeningState.STANDBY, VoiceState.UNAVAILABLE),
        # 백엔드가 알린 상태가 먼저입니다.
        (True, VoiceState.WORKING, ListeningState.STANDBY, VoiceState.WORKING),
        # 아직 알리지 않았으면 듣기 상태로 어림합니다.
        (True, None, ListeningState.LISTENING, VoiceState.LISTENING),
        (True, None, ListeningState.STANDBY, VoiceState.IDLE),
        # 백엔드가 이쪽의 듣기 상태를 아직 받지 못해 "쓸 수 없음"이라 해도 듣기 상태로 봅니다.
        (True, VoiceState.UNAVAILABLE, ListeningState.STANDBY, VoiceState.IDLE),
        # 음소거를 막 풀었으면 백엔드의 "음소거"는 지난 것입니다.
        (True, VoiceState.MUTED, ListeningState.STANDBY, VoiceState.IDLE),
        # 음성 대화 없이 도는 에이전트는 음성을 쓸 수 없습니다.
        (True, None, None, VoiceState.UNAVAILABLE),
        (True, VoiceState.UNAVAILABLE, None, VoiceState.UNAVAILABLE),
    ],
)
def test_tray_state_is_resolved_from_what_is_known(
    is_connected: bool,
    reported: VoiceState | None,
    listening: ListeningState | None,
    expected: VoiceState,
) -> None:
    state = resolve_tray_state(is_connected=is_connected, reported=reported, listening=listening)

    assert state is expected


def _listening_of(voice: "_Voice") -> ListeningState:
    """지금의 듣기 상태. 타입 검사가 앞의 확인으로 값을 좁혀 두지 않게 함수로 읽습니다."""
    return voice.listening_state


def test_a_reported_state_is_forgotten_while_disconnected() -> None:
    board = StatusBoard(initial_mode=ScreenMode.MAXIMIZED)
    board.set_reported(VoiceState.SPEAKING)

    view = board.view(is_connected=False, listening=ListeningState.STANDBY)

    assert view == TrayView(state=VoiceState.UNAVAILABLE, is_muted=False, mode=ScreenMode.MAXIMIZED)


async def test_mute_is_toggled_without_the_backend() -> None:
    link = FakeLink()
    link.is_connected = False
    voice = _Voice()
    tray = _Tray()
    panel = _panel(link, voice=voice, tray=tray)

    await panel.handle(HostCommand.TOGGLE_MUTE)
    assert _listening_of(voice) is ListeningState.MUTED
    assert tray.views[-1].is_muted
    assert tray.views[-1].state is VoiceState.MUTED

    await panel.handle(HostCommand.TOGGLE_MUTE)
    assert _listening_of(voice) is ListeningState.STANDBY
    assert not tray.views[-1].is_muted


async def test_emergency_stop_releases_input_stops_the_voice_and_tells_the_backend() -> None:
    link = FakeLink()
    voice = _Voice()
    device = FakeInputDevice()
    input_exit = InputExit(device=device)
    panel = _panel(link, voice=voice, input_exit=input_exit)

    with input_exit.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.press(PointerButton.LEFT)
        await panel.handle(HostCommand.EMERGENCY_STOP)

        # 눌려 있던 버튼을 놓고, 하던 조작의 다음 입력은 받지 않습니다.
        assert input_exit.buttons_down == set()
        with pytest.raises(InputBusyError):
            hold.move(10, 10)

    assert voice.stops == 1
    assert link.kinds() == [KIND_VOICE_STOP]
    # 한동안은 새로 잡지도 못합니다.
    with pytest.raises(InputBusyError), input_exit.hold(ACTOR_SCREEN_CONTROL):
        pass


async def test_emergency_stop_works_without_the_backend() -> None:
    link = FakeLink()
    link.is_connected = False
    voice = _Voice()
    panel = _panel(link, voice=voice)

    await panel.handle(HostCommand.EMERGENCY_STOP)

    assert voice.stops == 1
    assert link.sent == []


async def test_screen_mode_is_switched_and_reported() -> None:
    link = FakeLink()
    tray = _Tray()
    panel = _panel(link, voice=None, tray=tray)

    await panel.handle(HostCommand.TOGGLE_SCREEN_MODE)
    await panel.handle(HostCommand.OPEN_SCREEN)
    # 이미 최대화면 다시 알리지 않습니다.
    await panel.handle(HostCommand.OPEN_SCREEN)

    modes = [payload.mode for payload in link.payloads(KIND_DISPLAY_MODE)]  # type: ignore[attr-defined]
    assert modes == [ScreenMode.MINIMIZED, ScreenMode.MAXIMIZED]
    assert tray.views[-1].mode is ScreenMode.MAXIMIZED


async def test_what_the_backend_reports_reaches_the_tray() -> None:
    link = FakeLink()
    tray = _Tray()
    panel = _panel(link, voice=_Voice(), tray=tray)

    await _deliver(panel, KIND_VOICE_STATE, VoiceStateNotice(state=VoiceState.THINKING))
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))

    assert tray.views[-1] == TrayView(
        state=VoiceState.THINKING, is_muted=False, mode=ScreenMode.MINIMIZED
    )
    # 화면에서 바꾼 모드는 백엔드가 이미 알고 있어 다시 알리지 않습니다.
    assert link.sent == []


async def test_calling_asks_the_voice_session() -> None:
    voice = _Voice()
    panel = _panel(FakeLink(), voice=voice)

    await panel.handle(HostCommand.CALL)

    assert voice.calls == 1


async def test_commands_without_a_voice_session_do_nothing() -> None:
    link = FakeLink()
    panel = _panel(link, voice=None)

    await panel.handle(HostCommand.CALL)
    await panel.handle(HostCommand.TOGGLE_MUTE)

    assert link.sent == []


@pytest.fixture
async def running() -> AsyncIterator[tuple[StatusPanel, _Voice, _Tray, _Hotkeys]]:
    voice = _Voice()
    tray = _Tray()
    # 화면 모드 바꾸기의 키는 다른 프로그램이 쓰고 있습니다.
    hotkeys = _Hotkeys(taken=frozenset({_SETTINGS.hotkey_screen_mode}))
    panel = _panel(FakeLink(), voice=voice, tray=tray, hotkeys=hotkeys)
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: tray.submit is not None and len(tray.views) > 0)
    yield panel, voice, tray, hotkeys
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)
    assert tray.is_closed
    assert hotkeys.is_closed


async def test_hotkeys_are_registered_and_refusals_are_kept(
    running: tuple[StatusPanel, _Voice, _Tray, _Hotkeys],
) -> None:
    panel, _voice, _tray, hotkeys = running

    expected = hotkey_keys(_SETTINGS)
    del expected[HostCommand.TOGGLE_SCREEN_MODE]
    assert hotkeys.registered == expected
    assert panel.refused_hotkeys == frozenset({HostCommand.TOGGLE_SCREEN_MODE})


async def test_commands_from_another_thread_are_handled_in_order(
    running: tuple[StatusPanel, _Voice, _Tray, _Hotkeys],
) -> None:
    _running_panel, voice, tray, _hotkeys = running
    submit = tray.submit
    assert submit is not None

    # 트레이와 단축키는 자기 스레드에서 일을 넘깁니다.
    thread = threading.Thread(
        target=lambda: [submit(HostCommand.TOGGLE_MUTE), submit(HostCommand.CALL)]
    )
    thread.start()
    thread.join()

    await until(lambda: voice.calls == 1)
    assert voice.listening_state is ListeningState.MUTED
    assert tray.views[-1].state is VoiceState.MUTED


async def test_the_tray_follows_the_listening_state(
    running: tuple[StatusPanel, _Voice, _Tray, _Hotkeys],
) -> None:
    _running_panel, voice, tray, _hotkeys = running

    voice.listening_state = ListeningState.LISTENING

    await until(lambda: tray.views[-1].state is VoiceState.LISTENING)


def test_empty_hotkeys_are_not_registered() -> None:
    settings = AgentStatusSettings(_env_file=None, hotkey_call="", hotkey_mute=" Ctrl + Alt + M ")

    keys = hotkey_keys(settings)

    assert keys[HostCommand.CALL] == ""
    assert keys[HostCommand.TOGGLE_MUTE] == "ctrl+alt+m"


async def test_quit_on_the_tray_asks_the_scheduler_to_stop_everything() -> None:
    asked: list[str] = []

    async def request_quit() -> bool:
        asked.append("quit")
        return True

    panel = _panel(FakeLink(), voice=_Voice(), request_quit=request_quit)

    await panel.handle(HostCommand.QUIT)

    assert asked == ["quit"]


async def test_what_was_pressed_is_left_in_the_log(caplog: pytest.LogCaptureFixture) -> None:
    panel = _panel(FakeLink(), voice=_Voice())

    with caplog.at_level(logging.INFO):
        await panel.handle(HostCommand.CALL)

    # 화면에 변화가 없을 때 눌림이 닿았는지를 로그로 가립니다.
    assert "받았습니다: call" in caplog.text


async def test_quit_without_the_scheduler_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def request_quit() -> bool:
        return False

    # 작업 실행기에 붙어 있지 않으면 알리기만 하고 계속 돕니다.
    panel = _panel(FakeLink(), voice=_Voice(), request_quit=request_quit)
    await panel.handle(HostCommand.QUIT)
    assert "종료를 청하지 못했습니다" in caplog.text

    # 청할 길이 없이 조립된 패널은 "종료"를 그냥 넘깁니다.
    await _panel(FakeLink(), voice=_Voice()).handle(HostCommand.QUIT)


async def _hotkey_panel(taken: frozenset[str] = frozenset()) -> tuple[StatusPanel, _Hotkeys]:
    """단축키를 모두 등록해 둔 패널을 만듭니다."""
    hotkeys = _Hotkeys(taken)
    panel = _panel(FakeLink(), voice=_Voice(), hotkeys=hotkeys)
    # 멈추라는 신호를 켠 채로 돌리면, 시작할 때의 단축키만 등록하고 바로 돌아옵니다.
    stop_event = asyncio.Event()
    stop_event.set()
    await panel.run(stop_event)
    hotkeys.is_closed = False
    return panel, hotkeys


async def test_a_hotkey_is_changed_and_the_new_key_is_reported() -> None:
    panel, hotkeys = await _hotkey_panel()

    assert await panel.set_hotkey(HostCommand.TOGGLE_MUTE, "ctrl+shift+m")

    assert hotkeys.registered[HostCommand.TOGGLE_MUTE] == "ctrl+shift+m"
    state = panel.hotkey_states()[HostCommand.TOGGLE_MUTE]
    assert (state.keys, state.is_registered) == ("ctrl+shift+m", True)


async def test_a_key_that_cannot_be_taken_leaves_the_old_hotkey() -> None:
    panel, hotkeys = await _hotkey_panel()
    hotkeys.taken = frozenset({"ctrl+alt+p"})

    assert not await panel.set_hotkey(HostCommand.TOGGLE_MUTE, "ctrl+alt+p")

    state = panel.hotkey_states()[HostCommand.TOGGLE_MUTE]
    assert (state.keys, state.is_registered) == (_SETTINGS.hotkey_mute, True)


async def test_a_key_another_command_uses_is_not_accepted() -> None:
    panel, _hotkeys = await _hotkey_panel()

    assert not await panel.set_hotkey(HostCommand.TOGGLE_MUTE, _SETTINGS.hotkey_call)

    assert panel.hotkey_states()[HostCommand.TOGGLE_MUTE].keys == _SETTINGS.hotkey_mute


async def test_a_hotkey_can_be_removed_but_not_the_emergency_stop() -> None:
    panel, hotkeys = await _hotkey_panel()

    assert await panel.set_hotkey(HostCommand.CALL, "")
    assert not await panel.set_hotkey(HostCommand.EMERGENCY_STOP, "")

    assert HostCommand.CALL not in hotkeys.registered
    states = panel.hotkey_states()
    assert (states[HostCommand.CALL].keys, states[HostCommand.CALL].is_registered) == ("", False)
    assert states[HostCommand.EMERGENCY_STOP].keys == _SETTINGS.hotkey_stop


async def test_a_refused_startup_key_is_reported_and_can_be_tried_again() -> None:
    panel, hotkeys = await _hotkey_panel(frozenset({_SETTINGS.hotkey_mute}))
    assert not panel.hotkey_states()[HostCommand.TOGGLE_MUTE].is_registered

    # 그 키를 쓰던 프로그램이 끝난 뒤에 같은 키를 다시 고르면 등록됩니다.
    hotkeys.taken = frozenset()
    assert await panel.set_hotkey(HostCommand.TOGGLE_MUTE, _SETTINGS.hotkey_mute)

    assert panel.hotkey_states()[HostCommand.TOGGLE_MUTE].is_registered


async def test_hotkeys_cannot_be_changed_without_a_registrar() -> None:
    panel = _panel(FakeLink(), voice=_Voice())

    assert not panel.has_hotkeys
    assert not await panel.set_hotkey(HostCommand.CALL, "ctrl+alt+g")


async def test_the_backend_reads_and_changes_hotkeys_by_command() -> None:
    panel, hotkeys = await _hotkey_panel()
    hotkeys.taken = frozenset({"ctrl+alt+q"})
    control = HotkeyControl(panel)

    before = await control.status(NoArguments())
    assert {entry.action: entry.keys for entry in before.entries} == {
        HotkeyAction.CALL: "ctrl+alt+f",
        HotkeyAction.MUTE: "ctrl+alt+m",
        HotkeyAction.STOP: "ctrl+alt+backspace",
        HotkeyAction.SCREEN_MODE: "ctrl+alt+h",
        HotkeyAction.PANELS: "ctrl+alt+p",
    }

    # 글은 정해진 꼴로 고쳐 등록하고, 잡지 못한 키는 옛 키 그대로 알립니다.
    after = await control.change(
        HotkeysSetArguments(
            keys={HotkeyAction.CALL: " Ctrl + Shift + F ", HotkeyAction.MUTE: "ctrl+alt+q"}
        )
    )
    keys = {entry.action: entry.keys for entry in after.entries}
    assert keys[HotkeyAction.CALL] == "ctrl+shift+f"
    assert keys[HotkeyAction.MUTE] == "ctrl+alt+m"
    assert all(entry.is_registered for entry in after.entries)


async def test_a_key_that_is_not_a_combination_changes_nothing() -> None:
    panel, hotkeys = await _hotkey_panel()
    control = HotkeyControl(panel)

    with pytest.raises(ControlError) as refused:
        await control.change(
            HotkeysSetArguments(keys={HotkeyAction.CALL: "ctrl+shift+g", HotkeyAction.MUTE: "m"})
        )

    assert refused.value.code is ControlErrorCode.INVALID_ARGUMENTS
    assert hotkeys.registered[HostCommand.CALL] == _SETTINGS.hotkey_call


def _display(
    windows: FakeWindows,
    *,
    monitor_count: int = 1,
    fullscreen: FakeFullscreen | None = None,
    over_fullscreen: bool = False,
    uses_panel_windows: bool = False,
) -> DisplayDirector:
    rects = [
        ScreenRect(left=1920 * index, top=0, width=1920, height=1080)
        for index in range(monitor_count)
    ]
    monitors = FakeMonitors(rects)
    return DisplayDirector(
        windows=windows,
        monitors=monitors,
        fullscreen=fullscreen,
        over_fullscreen=over_fullscreen,
        uses_panel_windows=uses_panel_windows,
        survey_seconds=60.0,
        hide_delay_seconds=0.0,
    )


def _shown(windows: FakeWindows) -> dict[str, bool]:
    return {window.key: window.is_visible for window in windows.shown[-1]}


async def test_the_windows_follow_the_call_and_the_screen_mode() -> None:
    link = FakeLink()
    voice = _Voice()
    windows = FakeWindows()
    panel = _panel(link, voice=voice, display=_display(windows))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))

    # 백엔드가 화면 모드를 알리기 전에는 프라이데이 화면을 띄우지 않습니다.
    await until(lambda: len(windows.shown) > 0)
    assert windows.is_started
    assert _shown(windows) == {"screen": False, "overlay-0": False}
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))
    await until(lambda: _shown(windows) == {"screen": True, "overlay-0": False})

    # 최소화·음성 모드에서는 부른 동안에만 막과 마크를 띄웁니다.
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    await until(lambda: _shown(windows) == {"screen": False, "overlay-0": False})
    voice.listening_state = ListeningState.LISTENING
    await until(lambda: _shown(windows) == {"screen": False, "overlay-0": True})
    voice.listening_state = ListeningState.STANDBY
    await until(lambda: _shown(windows) == {"screen": False, "overlay-0": False})

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)
    assert windows.is_closed


def _panels_shown(windows: FakeWindows) -> set[bool]:
    """판의 창들이 보이는지. 모두 같으면 값이 하나입니다."""
    return {window.is_visible for window in windows.shown[-1] if window.kind is WindowKind.PANEL}


async def test_the_panels_are_set_aside_and_brought_back_by_the_hotkey() -> None:
    windows = FakeWindows()
    display = _display(windows, monitor_count=2, uses_panel_windows=True)
    panel = _panel(FakeLink(), voice=_Voice(), display=display)
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    opened = DisplayMode(mode=ScreenMode.MAXIMIZED, secondary=SecondaryView.PANELS)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, opened)
    await until(lambda: _panels_shown(windows) == {True})

    # 비켜 두면 판과 기능 창, 보조 모니터의 화면이 사라지고 마크만 남습니다(UX-01).
    await panel.handle(HostCommand.TOGGLE_PANELS)
    assert _panels_shown(windows) == {False}
    assert _shown(windows)["side"] is False
    assert _shown(windows)["overlay-0"] is True

    # 다시 누르면 돌아옵니다.
    await panel.handle(HostCommand.TOGGLE_PANELS)
    assert _panels_shown(windows) == {True}
    assert _shown(windows)["side"] is True

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_panels_set_aside_come_back_when_the_screen_is_opened_again() -> None:
    link = FakeLink()
    windows = FakeWindows()
    panel = _panel(link, voice=_Voice(), display=_display(windows, uses_panel_windows=True))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))
    await panel.handle(HostCommand.TOGGLE_PANELS)
    assert _panels_shown(windows) == {False}

    # 화면 모드를 바꿨다가 다시 열면 판이 보입니다. 화면을 열었는데 판이 없으면 고장으로 보입니다.
    await panel.handle(HostCommand.TOGGLE_SCREEN_MODE)
    await panel.handle(HostCommand.TOGGLE_SCREEN_MODE)
    assert _panels_shown(windows) == {True}

    # 화면의 단추로 바꾼 모드(백엔드가 알림)도 같습니다.
    await panel.handle(HostCommand.TOGGLE_PANELS)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))
    assert _panels_shown(windows) == {True}

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_panels_set_aside_come_back_when_the_tray_icon_opens_the_screen() -> None:
    windows = FakeWindows()
    panel = _panel(FakeLink(), voice=_Voice(), display=_display(windows, uses_panel_windows=True))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))
    await panel.handle(HostCommand.TOGGLE_PANELS)
    assert _panels_shown(windows) == {False}

    # 최대화 모드인 채로 판만 비켜 둔 때에도, 트레이 아이콘을 누르면 판이 돌아옵니다.
    await panel.handle(HostCommand.OPEN_SCREEN)
    assert _panels_shown(windows) == {True}

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_setting_the_panels_aside_leaves_the_single_screen_window_alone() -> None:
    windows = FakeWindows()
    panel = _panel(FakeLink(), voice=_Voice(), display=_display(windows))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))

    # 프라이데이 화면 하나로 그릴 때는 마크도 그 창이 그리므로 감추지 않습니다.
    await panel.handle(HostCommand.TOGGLE_PANELS)
    assert _shown(windows)["screen"] is True

    # 창을 띄우지 않는 곳에서는 할 일이 없습니다.
    await _panel(FakeLink(), voice=None).handle(HostCommand.TOGGLE_PANELS)

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_the_side_screen_follows_what_the_backend_chose_for_the_second_monitor() -> None:
    link = FakeLink()
    windows = FakeWindows()
    panel = _panel(link, voice=_Voice(), display=_display(windows, monitor_count=2))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)

    # 백엔드가 알리기 전에는 보조 모니터의 화면이 없습니다.
    assert "side" not in _shown(windows)

    # 화면 모드와 함께 보조 모니터에 띄울 것이 옵니다(UI-11).
    chosen = DisplayMode(mode=ScreenMode.MAXIMIZED, secondary=SecondaryView.PANELS)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, chosen)
    await until(lambda: _shown(windows).get("side") is True)

    # 띄울 것을 싣지 않은 알림은 앞서 고른 것을 그대로 둡니다.
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    await until(lambda: _shown(windows).get("side") is False)

    # 띄우지 않기로 하면 창을 없앱니다.
    none = DisplayMode(mode=ScreenMode.MAXIMIZED, secondary=SecondaryView.NONE)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, none)
    await until(lambda: "side" not in _shown(windows) and _shown(windows)["screen"] is True)

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_a_screen_the_backend_opens_by_itself_stays_closed_behind_a_fullscreen_program() -> (
    None
):
    link = FakeLink()
    windows = FakeWindows()
    fullscreen = FakeFullscreen()
    panel = _panel(link, voice=_Voice(), display=_display(windows, fullscreen=fullscreen))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    link.clear()

    # 게임이나 발표가 화면을 독점하고 있으면, 눈으로 봐야 할 내용이 생겨도 화면을 열지 않습니다(UI-12).
    fullscreen.value = True
    opened = DisplayMode(mode=ScreenMode.MAXIMIZED, is_automatic=True)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, opened)
    assert _shown(windows)["screen"] is False
    # 따르지 않았다고 지금의 모드를 다시 알립니다.
    assert link.payloads(KIND_DISPLAY_MODE) == [DisplayMode(mode=ScreenMode.MINIMIZED)]

    # 사용자가 시킨 것(단추, 말)은 그대로 따릅니다.
    link.clear()
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MAXIMIZED))
    await until(lambda: _shown(windows)["screen"] is True)
    assert link.payloads(KIND_DISPLAY_MODE) == []

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


@pytest.mark.parametrize(
    ("is_busy", "over_fullscreen"), [(False, False), (True, True)], ids=["free", "allowed"]
)
async def test_a_screen_the_backend_opens_by_itself_is_shown_when_nothing_holds_it_back(
    is_busy: bool, over_fullscreen: bool
) -> None:
    link = FakeLink()
    windows = FakeWindows()
    fullscreen = FakeFullscreen()
    fullscreen.value = is_busy
    display = _display(windows, fullscreen=fullscreen, over_fullscreen=over_fullscreen)
    panel = _panel(link, voice=_Voice(), display=display)
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(windows.shown) > 0)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    link.clear()

    opened = DisplayMode(mode=ScreenMode.MAXIMIZED, is_automatic=True)
    await _deliver(panel, KIND_DISPLAY_SET_MODE, opened)

    await until(lambda: _shown(windows)["screen"] is True)
    assert link.payloads(KIND_DISPLAY_MODE) == []
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_broken_windows_do_not_stop_the_tray_or_the_emergency_stop() -> None:
    link = FakeLink()
    voice = _Voice()
    tray = _Tray()
    windows = FakeWindows()
    windows.is_broken = True
    panel = _panel(link, voice=voice, tray=tray, display=_display(windows))
    stop_event = asyncio.Event()
    task = asyncio.create_task(panel.run(stop_event))
    await until(lambda: len(tray.views) > 0)

    await panel.handle(HostCommand.TOGGLE_MUTE)
    await panel.handle(HostCommand.EMERGENCY_STOP)

    assert tray.views[-1].is_muted
    assert voice.stops == 1
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


def _agent_settings(display: AgentDisplaySettings) -> AgentSettings:
    token = SecretStr("t" * 40)
    return AgentSettings(
        app=AppSettings(_env_file=None),
        logging=LoggingSettings(_env_file=None),
        backend_endpoint=BackendEndpointSettings(_env_file=None),
        backend_link=AgentBackendLinkSettings(token=token, _env_file=None),
        voice=AgentVoiceSettings(_env_file=None),
        wake=AgentWakeSettings(_env_file=None),
        audio=AgentAudioSettings(_env_file=None),
        power=AgentPowerSettings(_env_file=None),
        screen=AgentScreenSettings(_env_file=None),
        status=_SETTINGS,
        scheduler_link=SchedulerAgentLinkSettings(token=token, _env_file=None),
        alarm=AlarmSettings(_env_file=None),
        display=display,
        web_endpoint=WebEndpointSettings(_env_file=None),
        screen_access=ScreenAccessSettings(_env_file=None),
    )


def test_there_is_no_display_director_outside_windows() -> None:
    settings = _agent_settings(AgentDisplaySettings(_env_file=None))

    assert build_display_director(settings) is None


def test_the_display_can_be_turned_off() -> None:
    display = AgentDisplaySettings(_env_file=None, enabled=False, command=["python", "-c", "pass"])

    assert build_display_director(_agent_settings(display)) is None
