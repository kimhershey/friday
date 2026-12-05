"""
@file test_status_panel.py
@description 상태 표시와 긴급 정지(HST-STAT-01~03) — 트레이에 보일 상태를 정하는 규칙과, 트레이와 단축키로 시킨 일을 가짜 장치로 확인합니다.
@module agent.tests.test_status_panel
"""

import asyncio
import threading
from collections.abc import AsyncIterator

import pytest
from pydantic import BaseModel

from agent.control.input_exit import ACTOR_SCREEN_CONTROL, InputBusyError, InputExit
from agent.link.ports import LinkChannel
from agent.status.assembly import StatusDevices, build_status_panel, hotkey_keys
from agent.status.ports import HostCommand, Submit, TrayView
from agent.status.status_board import StatusBoard, resolve_tray_state
from agent.status.status_panel import RequestQuit, StatusPanel
from agent.tests.input_fakes import FakeInputDevice
from agent.tests.voice_fakes import FakeLink, until
from shared.config.settings import AgentStatusSettings
from shared.domain.display import ScreenMode
from shared.domain.voice import ListeningState, VoiceState
from shared.protocol.envelope import Envelope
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
) -> StatusPanel:
    return build_status_panel(
        _SETTINGS,
        link=link,
        devices=StatusDevices(tray=tray, hotkeys=hotkeys),
        voice=voice,
        input_exit=input_exit,
        request_quit=request_quit,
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
