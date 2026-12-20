"""
@file status_panel.py
@description 상태 표시와 긴급 정지(HST-STAT-01~03) — 트레이와 단축키로 시킨 일을 하고, 바뀐 상태를 트레이에 보입니다.
@module agent.status.status_panel

- 음소거와 긴급 정지는 백엔드나 모델이 멈춰 있어도 이 안에서 바로 처리합니다(NF-11).
- 트레이와 단축키의 스레드에서 온 일은 이벤트 루프로 옮겨 차례대로 처리합니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from agent.control.input_exit import InputExit
from agent.link.ports import LinkChannel, LinkClosedError
from agent.status.display_director import DisplayDirector
from agent.status.ports import HostCommand, HotkeyRegistrar, Submit, TrayIcon, TrayView
from agent.status.status_board import StatusBoard
from shared.domain.display import ScreenMode
from shared.domain.voice import ListeningState
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    KIND_VOICE_STATE,
    KIND_VOICE_STOP,
    DisplayMode,
    VoiceStateNotice,
    VoiceStop,
)
from shared.protocol.router import MessageRouter

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HotkeyState:
    """
    일 하나의 단축키.

    @param keys: 지금의 키 조합. 두지 않았으면 빈 글
    @param is_registered: 운영체제에 등록돼 눌리면 듣는지
    """

    keys: str
    is_registered: bool


# 프라이데이를 모두 끝내 달라고 청하는 함수. 청을 보냈으면 True를 돌려줍니다.
type RequestQuit = Callable[[], Awaitable[bool]]


class PanelLink(Protocol):
    """상태 패널이 백엔드 연결에 바라는 것."""

    @property
    def is_connected(self) -> bool:
        """백엔드와 연결돼 있는지."""
        ...

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        """메시지 하나를 보냅니다. 연결이 없으면 오류를 냅니다."""
        ...


class PanelVoice(Protocol):
    """상태 패널이 음성 대화에 바라는 것."""

    @property
    def listening_state(self) -> ListeningState:
        """지금의 듣기 상태."""
        ...

    async def set_muted(self, is_muted: bool) -> None:
        """음소거를 켜거나 끕니다."""
        ...

    async def call(self) -> None:
        """호출어 대신 눌러서 부릅니다."""
        ...

    async def emergency_stop(self) -> None:
        """내던 소리와 듣던 말을 그 자리에서 멈춥니다."""
        ...


class StatusPanel:
    """트레이와 단축키를 맡는 상태 패널."""

    def __init__(
        self,
        *,
        link: PanelLink,
        board: StatusBoard,
        voice: PanelVoice | None,
        input_exit: InputExit | None,
        tray: TrayIcon | None,
        hotkeys: HotkeyRegistrar | None,
        hotkey_keys: Mapping[HostCommand, str],
        refresh_seconds: float,
        stop_block_seconds: float,
        request_quit: RequestQuit | None = None,
        display: DisplayDirector | None = None,
    ) -> None:
        """
        @param link: 백엔드 연결
        @param board: 트레이에 보일 상태를 모아 두는 곳
        @param voice: 음성 대화. 소리 장치 없이 돌면 None
        @param input_exit: 마우스와 키보드 입력의 출구. 긴급 정지 때 눌린 것을 놓습니다. 없으면 None
        @param tray: 트레이 아이콘. 이 운영체제에서 쓸 수 없으면 None
        @param hotkeys: 전역 단축키. 이 운영체제에서 쓸 수 없으면 None
        @param hotkey_keys: 일마다의 단축키. 빈 글이면 그 일에는 단축키를 두지 않습니다.
        @param refresh_seconds: 듣기 상태와 연결이 바뀌었는지 살피는 간격
        @param stop_block_seconds: 긴급 정지 뒤 마우스와 키보드 입력을 받지 않는 시간
        @param request_quit: 프라이데이를 모두 끝내 달라고 작업 실행기에 청하는 함수. 없으면 "종료"를 받지 않습니다.
        @param display: 프라이데이의 창을 띄우고 감추는 쪽. 이 운영체제에서 쓸 수 없으면 None
        """
        self._request_quit = request_quit
        self._display = display
        self._link = link
        self._board = board
        self._voice = voice
        self._input_exit = input_exit
        self._tray = tray
        self._hotkeys = hotkeys
        self._hotkey_keys = dict(hotkey_keys)
        self._refresh_seconds = refresh_seconds
        self._stop_block_seconds = stop_block_seconds
        self._commands: asyncio.Queue[HostCommand] = asyncio.Queue()
        self._shown: TrayView | None = None
        # 등록하지 못한 단축키. 설정 화면이 알릴 수 있게 남겨 둡니다.
        self._refused: set[HostCommand] = set()

    @property
    def refused_hotkeys(self) -> frozenset[HostCommand]:
        """다른 프로그램이 쓰고 있어 등록하지 못한 단축키의 일."""
        return frozenset(self._refused)

    @property
    def has_hotkeys(self) -> bool:
        """이 운영체제에서 전역 단축키를 쓸 수 있는지."""
        return self._hotkeys is not None

    def hotkey_states(self) -> dict[HostCommand, HotkeyState]:
        """
        일마다의 단축키와 등록 여부를 알립니다.

        @returns: 단축키를 둘 수 있는 일마다의 지금 키와, 눌리면 듣는지
        """
        return {
            command: HotkeyState(
                keys=keys, is_registered=keys != "" and command not in self._refused
            )
            for command, keys in self._hotkey_keys.items()
        }

    async def set_hotkey(self, command: HostCommand, keys: str) -> bool:
        """
        그 일의 단축키를 바꿉니다. 잡지 못하면 옛 키를 그대로 둡니다(UI-19).

        @param command: 단축키로 시킬 일
        @param keys: 정해진 꼴로 적은 키 조합("ctrl+alt+m"). 빈 글이면 단축키를 없앱니다.
        @returns: 바꿨으면 True. 다른 프로그램이나 다른 일이 쓰는 키, 비울 수 없는 일이면 False
        """
        hotkeys = self._hotkeys
        if hotkeys is None or command not in self._hotkey_keys:
            return False
        current = self._hotkey_keys[command]

        # 1) 단축키를 없앱니다. 긴급 정지는 없앨 수 없습니다(NF-11).
        if keys == "":
            if command is HostCommand.EMERGENCY_STOP:
                return False
            await asyncio.to_thread(hotkeys.unregister, command)
            self._hotkey_keys[command] = ""
            self._refused.discard(command)
            return True

        # 2) 이미 그 키로 듣고 있으면 할 일이 없습니다.
        if keys == current and command not in self._refused:
            return True

        # 3) 다른 일이 쓰는 키는 받지 않습니다.
        is_used = any(
            other is not command and used == keys for other, used in self._hotkey_keys.items()
        )
        if is_used:
            return False

        # 4) 새 키를 잡습니다. 잡지 못하면 옛 키가 그대로 남습니다.
        if not await asyncio.to_thread(hotkeys.register, command, keys):
            return False
        self._hotkey_keys[command] = keys
        self._refused.discard(command)
        return True

    def register_handlers(self, router: MessageRouter[LinkChannel]) -> None:
        """
        백엔드가 보내는 상태 메시지의 처리기를 연결에 등록합니다.

        @param router: 백엔드 연결의 수신 처리기 등록부
        """
        router.register(KIND_VOICE_STATE, VoiceStateNotice, self._on_voice_state)
        router.register(KIND_DISPLAY_SET_MODE, DisplayMode, self._on_set_mode)

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 시킨 일을 하고 트레이를 고칩니다.

        @param stop_event: 켜지면 트레이와 단축키를 놓고 돌아옵니다.
        """
        loop = asyncio.get_running_loop()

        def submit(command: HostCommand) -> None:
            # 트레이와 단축키의 스레드에서 불립니다. 이벤트 루프로 옮깁니다.
            loop.call_soon_threadsafe(self._commands.put_nowait, command)

        self._start_devices(submit)
        stopping = asyncio.create_task(stop_event.wait())
        try:
            while not stop_event.is_set():
                self._refresh()
                taking = asyncio.create_task(self._commands.get())
                done, _pending = await asyncio.wait(
                    {taking, stopping},
                    timeout=self._refresh_seconds,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if taking not in done:
                    taking.cancel()
                    continue
                await self.handle(taking.result())
        finally:
            stopping.cancel()
            self._close_devices()

    async def handle(self, command: HostCommand) -> None:
        """
        트레이나 단축키로 시킨 일 하나를 합니다. 한 일이 실패해도 다음 일을 받습니다.

        @param command: 시킨 일
        """
        # 무엇을 눌렀는지 남겨 둡니다. 화면에 변화가 없을 때 눌림이 닿았는지를 로그로 가릴 수 있습니다.
        logger.info("트레이나 단축키로 시킨 일을 받았습니다: %s", command.value)
        try:
            await self._do(command)
        except Exception:
            logger.exception("트레이나 단축키로 시킨 일을 하지 못했습니다: %s", command.value)
        self._refresh()

    async def _do(self, command: HostCommand) -> None:
        match command:
            case HostCommand.CALL:
                if self._voice is not None:
                    await self._voice.call()
            case HostCommand.TOGGLE_MUTE:
                await self._toggle_mute()
            case HostCommand.EMERGENCY_STOP:
                await self._emergency_stop()
            case HostCommand.TOGGLE_SCREEN_MODE:
                await self._change_mode(_other_mode(self._board.mode))
            case HostCommand.TOGGLE_PANELS:
                self._toggle_panels()
            case HostCommand.OPEN_SCREEN:
                await self._open_screen()
            case HostCommand.QUIT:
                await self._quit()

    async def _quit(self) -> None:
        """트레이의 "종료": 작업 실행기에 청해 프라이데이를 모두 내립니다. 호스트 에이전트도 함께 내려갑니다."""
        if self._request_quit is None:
            return
        if not await self._request_quit():
            logger.warning("작업 실행기에 붙어 있지 않아 종료를 청하지 못했습니다")

    async def _toggle_mute(self) -> None:
        if self._voice is None:
            return
        is_muted = self._voice.listening_state is ListeningState.MUTED
        await self._voice.set_muted(not is_muted)

    async def _emergency_stop(self) -> None:
        """긴급 정지: 이 PC에서 할 수 있는 것부터 멈추고, 그 뒤에 백엔드에 알립니다(NF-11)."""
        # 1) 눌린 버튼과 키를 놓고, 한동안 새 입력을 받지 않습니다. 하던 화면 조작이 여기서 그칩니다.
        if self._input_exit is not None:
            self._input_exit.block(self._stop_block_seconds)
        # 2) 내던 소리와 듣던 말을 멈춥니다.
        if self._voice is not None:
            await self._voice.emergency_stop()
        # 3) 하던 답을 멈추게 합니다. 백엔드가 응답하지 않아도 위의 일은 이미 끝났습니다.
        await self._send(KIND_VOICE_STOP, VoiceStop())
        logger.info("긴급 정지를 했습니다.")

    def _toggle_panels(self) -> None:
        """판과 기능 창을 비켜 두거나 다시 봅니다(UX-01). 창을 띄우지 않는 곳에서는 할 일이 없습니다."""
        if self._display is None:
            return
        self._display.set_panels_hidden(not self._display.are_panels_hidden)
        self._refresh()

    def _show_panels_again(self) -> None:
        """화면 모드가 바뀌면 비켜 둔 판을 다시 봅니다. 화면을 새로 열었는데 판이 없으면 고장으로 보입니다."""
        if self._display is not None:
            self._display.set_panels_hidden(False)

    async def _open_screen(self) -> None:
        """
        트레이 아이콘으로 화면을 엽니다.

        이미 최대화 모드에서 판만 비켜 둔 때에도 판을 다시 보입니다. 아이콘을 눌렀는데 아무것도 뜨지 않으면
        단축키를 모르는 사람은 판을 되찾을 길이 없습니다.
        """
        self._show_panels_again()
        await self._change_mode(ScreenMode.MAXIMIZED)

    async def _change_mode(self, mode: ScreenMode) -> None:
        if mode is self._board.mode:
            return
        self._show_panels_again()
        self._board.set_mode(mode)
        await self._send(KIND_DISPLAY_MODE, DisplayMode(mode=mode))

    async def _send(self, kind: str, payload: BaseModel) -> None:
        """백엔드에 알립니다. 연결이 없으면 알리지 않고 넘어갑니다."""
        if not self._link.is_connected:
            return
        try:
            await self._link.send(kind, payload)
        except LinkClosedError:
            logger.info("백엔드와 끊겨 %s을(를) 알리지 못했습니다.", kind)

    # ── 백엔드가 보낸 메시지 ────────────────────────────────────

    async def _on_voice_state(
        self, payload: VoiceStateNotice, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        self._board.set_reported(payload.state)
        self._refresh()

    async def _on_set_mode(
        self, payload: DisplayMode, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        # 보조 모니터에 띄울 것도 함께 옵니다(UI-11).
        if payload.secondary is not None:
            self._board.set_secondary(payload.secondary)
        # 백엔드가 스스로 여는 화면은 화면을 독점하는 프로그램 위에 띄우지 않습니다(UI-12).
        # 따르지 않았으면 지금의 모드를 다시 알려, 백엔드와 화면이 그 모드로 돌아가게 합니다.
        if payload.is_automatic and self._holds_back(payload.mode):
            self._refresh()
            await self._send(KIND_DISPLAY_MODE, DisplayMode(mode=self._board.mode))
            logger.info("전체 화면 프로그램이 앞에 있어 프라이데이 화면을 스스로 열지 않았습니다.")
            return
        # 화면의 단추로 바꾼 모드입니다. 백엔드는 이미 알고 있으므로 다시 알리지 않습니다.
        if payload.mode is not self._board.mode:
            self._show_panels_again()
        self._board.set_mode(payload.mode)
        self._refresh()

    def _holds_back(self, mode: ScreenMode) -> bool:
        """백엔드가 스스로 바꾸려는 모드를 지금은 따르지 않아야 하는지 봅니다."""
        is_opening = mode is ScreenMode.MAXIMIZED and self._board.mode is not ScreenMode.MAXIMIZED
        if not is_opening or self._display is None:
            return False
        return self._display.blocks_automatic_screen()

    # ── 트레이와 단축키 ─────────────────────────────────────────

    def _refresh(self) -> None:
        """보일 상태가 바뀌었으면 트레이를 고칩니다."""
        listening = self._voice.listening_state if self._voice is not None else None
        is_connected = self._link.is_connected
        if not is_connected:
            # 끊긴 동안의 상태는 알 수 없습니다. 다시 붙으면 백엔드가 새로 알려 줍니다.
            self._board.set_reported(None)
        view = self._board.view(is_connected=is_connected, listening=listening)
        self._update_display(view, listening)
        if view == self._shown:
            return
        self._shown = view
        if self._tray is not None:
            self._tray.show(view)

    def _update_display(self, view: TrayView, listening: ListeningState | None) -> None:
        """창을 지금의 상태에 맞춥니다. 창이 말썽이어도 음소거와 긴급 정지는 그대로 듣습니다(NF-11)."""
        if self._display is None:
            return
        try:
            self._display.update(
                view,
                listening,
                is_mode_known=self._board.is_mode_known,
                secondary=self._board.secondary,
            )
        except Exception:
            logger.exception("프라이데이의 창을 맞추지 못했습니다")

    def _start_devices(self, submit: Submit) -> None:
        if self._display is not None:
            self._display.start()
        if self._tray is not None:
            self._tray.start(submit)
        if self._hotkeys is None:
            return
        self._hotkeys.start(submit)
        for command, keys in self._hotkey_keys.items():
            if keys == "":
                continue
            if not self._hotkeys.register(command, keys):
                self._refused.add(command)
                logger.warning("단축키를 등록하지 못했습니다: %s", command.value)

    def _close_devices(self) -> None:
        if self._hotkeys is not None:
            self._hotkeys.close()
        if self._tray is not None:
            self._tray.close()
        if self._display is not None:
            self._display.close()


def _other_mode(mode: ScreenMode) -> ScreenMode:
    """두 화면 모드 가운데 다른 쪽을 돌려줍니다."""
    if mode is ScreenMode.MAXIMIZED:
        return ScreenMode.MINIMIZED
    return ScreenMode.MAXIMIZED
