"""
@file text_entry.py
@description PC 제어와 조회(HST-CTL-07) — 지금 쓰는 창에 글을 받아 적고, 클립보드를 읽고 씁니다(PC-09).
@module agent.control.text_entry

운영체제를 다루는 일은 `TextController`에 맡기고, 여기서는 적을 글을 다듬고 지켜야 할 것을 지킵니다.
- 글자가 아닌 제어 문자는 뺍니다. 탭은 칸을 옮기는 키로 듣는 곳이 많아 빈칸으로 바꿉니다.
- 줄바꿈은 줄만 바꾸는 키로 넣습니다. 보내기나 확인으로 듣는 Enter는 누르지 않습니다.
- 터미널 창에는 줄바꿈이 든 글을 적지 않습니다(줄바꿈이 곧 명령 실행이라 셸 명령의 승인을 비켜 가게 됨).
- 프라이데이의 대화 판에 글로 시켜 그 판이 맨 앞에 있으면, 바로 전에 쓰던 창을 다시 앞으로 가져와 적습니다.
"""

import asyncio
from functools import partial

from agent.control.app_names import best_matches, fold_name
from agent.control.input_exit import ACTOR_TEXT_ENTRY, InputBusyError, InputExit
from agent.control.ports import (
    AppController,
    AppWindow,
    ControlError,
    TextController,
    WindowShowState,
)
from shared.protocol.host_control import (
    ClipboardReadArguments,
    ClipboardReadData,
    ClipboardWriteArguments,
    ClipboardWriteData,
    ControlErrorCode,
    TextTypeArguments,
    TextTypeData,
)

_LINE_BREAK = "\n"
# 쓰던 창을 앞으로 가져온 뒤, 글을 적기 전에 기다리는 시간(초).
_FOCUS_SETTLE_SECONDS = 0.2
# 줄바꿈이 곧 명령 실행인 프로그램(견주기 좋게 줄인 이름).
_TERMINAL_KEYS = frozenset(
    fold_name(name)
    for name in (
        "cmd",
        "powershell",
        "pwsh",
        "WindowsTerminal",
        "wt",
        "conhost",
        "OpenConsole",
        "bash",
        "wsl",
        "mintty",
        "alacritty",
        "wezterm",
        "wezterm-gui",
        "putty",
    )
)

_FAILED = "{action} 못했습니다: {reason}"
_NOTHING_TO_TYPE = "적을 글자가 없습니다."
_NO_WINDOW = "글을 받을 창이 없습니다. 적을 곳을 눌러 커서를 둔 뒤에 다시 해야 합니다."
_TERMINAL_LINE_BREAK = (
    "터미널 창({name})에는 줄바꿈이 든 글을 적지 않습니다. 줄바꿈이 곧 명령 실행이기 때문입니다. "
    "명령을 돌리려면 셸 명령 도구를 써야 합니다."
)
_NO_NAMED_WINDOW = '"{name}"의 창이 떠 있지 않아 적지 않았습니다. 먼저 그 프로그램을 열어야 합니다.'
_NOT_FOCUSED = '"{name}"의 창을 앞으로 가져오지 못해 적지 않았습니다.'
_INPUT_BUSY = "다른 입력이 나가는 중이라 글을 적지 못했습니다. 조금 뒤에 다시 해야 합니다."


def clean_text(text: str) -> str:
    """
    적을 글을 다듬습니다.

    @param text: 받은 글
    @returns: 줄바꿈을 \\n 하나로 맞추고, 탭을 빈칸으로 바꾸고, 그 밖의 제어 문자를 뺀 글
    """
    unified = text.replace("\r\n", _LINE_BREAK).replace("\r", _LINE_BREAK).replace("\t", " ")
    kept = [letter for letter in unified if letter == _LINE_BREAK or letter.isprintable()]
    return "".join(kept)


def is_terminal(app_name: str) -> bool:
    """줄바꿈이 곧 명령 실행인 프로그램인지 봅니다."""
    return fold_name(app_name) in _TERMINAL_KEYS


class TextEntry:
    """받아 적기와 클립보드 명령을 받아 운영체제에 시킵니다."""

    def __init__(
        self,
        controller: TextController,
        *,
        apps: AppController | None = None,
        exit_: InputExit | None = None,
    ) -> None:
        """
        @param controller: 글을 적고 클립보드를 다루는 구현
        @param apps: 창을 알아보는 구현. 있으면 글을 받는 창을 확인하고 결과에 적습니다.
        @param exit_: 입력 출구. 비우면 이 글 적기만 쓰는 출구를 만듭니다. 글은 늘 출구로만 나갑니다(PRE-01).
        """
        self._controller = controller
        self._apps = apps
        self._exit = exit_ or InputExit(typist=controller)

    def _type_through_exit(self, text: str) -> None:
        """입력 출구를 잡고 글을 적습니다. 다른 주체가 입력을 내는 중이면 적지 않습니다."""
        try:
            with self._exit.hold(ACTOR_TEXT_ENTRY) as hold:
                hold.type_text(text)
        except InputBusyError as error:
            raise ControlError(ControlErrorCode.FAILED, _INPUT_BUSY) from error

    async def _call[ResultT](self, action: str, work: partial[ResultT]) -> ResultT:
        """운영체제를 다루는 일을 다른 스레드에서 하고, 오류를 사람이 읽는 까닭으로 옮깁니다."""
        try:
            return await asyncio.to_thread(work)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            detail = _FAILED.format(action=action, reason=reason)
            raise ControlError(ControlErrorCode.FAILED, detail) from error

    async def _foreground(self) -> AppWindow | None:
        """
        지금 쓰는(맨 앞의) 창을 찾습니다. 창을 알아볼 수 없으면 None.

        프라이데이의 대화 판에 글로 시키면 그 판이 맨 앞에 와 있습니다. 그때는 바로 전에 쓰던 창을
        다시 앞으로 가져와 거기에 적습니다. 바탕 화면처럼 프라이데이의 것이 아닌 곳이 앞에 있으면 적지 않습니다.
        """
        if self._apps is None:
            return None
        windows = await self._call("창을 알아보지", partial(self._apps.windows))
        for window in windows:
            if window.is_foreground:
                return window
        last_used = await self._return_to_last_used(windows)
        if last_used is not None:
            return last_used
        raise ControlError(ControlErrorCode.FAILED, _NO_WINDOW)

    async def _return_to_last_used(self, windows: list[AppWindow]) -> AppWindow | None:
        """
        프라이데이의 판이 맨 앞에 있을 때, 바로 전에 쓰던 창을 앞으로 가져옵니다.

        @param windows: 떠 있는 창(앞에 있는 것부터)
        @returns: 앞으로 가져온 창. 프라이데이의 판이 앞에 있지 않거나, 가져올 창이 없거나, 가져오지 못했으면 None
        """
        if self._apps is None:
            return None
        if not await self._call("창을 알아보지", partial(self._apps.is_own_foreground)):
            return None
        for window in windows:
            state = await self._call("창을 알아보지", partial(self._apps.show_state, window))
            # 내려 둔 창은 쓰던 창이 아닙니다.
            if state is WindowShowState.MINIMIZED:
                continue
            if not await self._call("창을 앞으로 가져오지", partial(self._apps.focus, window)):
                return None
            # 창이 앞으로 와서 커서가 놓일 틈을 둡니다.
            await asyncio.sleep(_FOCUS_SETTLE_SECONDS)
            return window
        return None

    async def _named(self, name: str | None, *, is_guessed: bool) -> AppWindow | None:
        """
        이름에 맞는 프로그램의 창을 찾아 앞으로 가져옵니다.

        사용자가 "메모장에 적어 줘"라고 했는데 다른 창이 앞에 있으면 글이 엉뚱한 창에 적힙니다.
        그래서 이름을 받았으면 그 프로그램의 창(앞에 있는 것부터)을 찾아 앞으로 가져온 뒤에 적게 합니다.

        @param name: 프로그램의 이름. 없으면 찾지 않습니다.
        @param is_guessed: 이름이 짐작인지. 짐작이면 창이 없을 때 None을 돌려 지금 쓰는 창에 적게 합니다.
        @returns: 앞으로 가져온 창. 이름이 없거나, 짐작한 이름의 창이 없으면 None
        @raises ControlError: 짐작이 아닌 이름의 창이 없거나, 창을 앞으로 가져오지 못했을 때
        """
        if name is None or self._apps is None:
            return None
        windows = await self._call("창을 알아보지", partial(self._apps.windows))
        # 1. 프로그램의 이름으로 먼저, 없으면 창의 제목으로 찾습니다.
        matched = best_matches(name, [window.app_name for window in windows])
        if not matched:
            matched = best_matches(name, [window.title for window in windows])
        if not matched:
            if is_guessed:
                return None
            raise ControlError(ControlErrorCode.FAILED, _NO_NAMED_WINDOW.format(name=name))

        # 2. 앞에 있지 않으면 앞으로 가져오고, 커서가 놓일 틈을 둡니다.
        window = windows[matched[0]]
        if window.is_foreground:
            return window
        if not await self._call("창을 앞으로 가져오지", partial(self._apps.focus, window)):
            raise ControlError(ControlErrorCode.FAILED, _NOT_FOCUSED.format(name=name))
        await asyncio.sleep(_FOCUS_SETTLE_SECONDS)
        return window

    async def type(self, arguments: TextTypeArguments) -> TextTypeData:
        """
        지금 쓰는 창의 커서 자리에 글을 적습니다.

        @raises ControlError: 적을 글자가 없거나, 받을 창이 없거나, 터미널에 줄바꿈을 넣으려 하거나, 넣지 못했을 때
        """
        # 1. 글을 다듬습니다.
        text = clean_text(arguments.text)
        if not text.strip():
            raise ControlError(ControlErrorCode.FAILED, _NOTHING_TO_TYPE)
        line_breaks = text.count(_LINE_BREAK)

        # 2. 글을 받을 창을 확인합니다. 프로그램을 정해 주었으면 그 창을 앞으로 가져옵니다.
        window = await self._named(arguments.app_name, is_guessed=arguments.app_name_guessed)
        if window is None:
            window = await self._foreground()
        if window is not None and line_breaks > 0 and is_terminal(window.app_name):
            detail = _TERMINAL_LINE_BREAK.format(name=window.app_name)
            raise ControlError(ControlErrorCode.FAILED, detail)

        # 3. 적습니다.
        await self._call("글을 적지", partial(self._type_through_exit, text))
        typed = len(text) - line_breaks
        if window is None or self._apps is None:
            return TextTypeData(typed_characters=typed, line_breaks=line_breaks)
        rect = await self._call("창을 알아보지", partial(self._apps.frame, window))
        return TextTypeData(
            typed_characters=typed,
            line_breaks=line_breaks,
            app_name=window.app_name,
            window_title=window.title,
            rect=rect,
        )

    async def read_clipboard(self, arguments: ClipboardReadArguments) -> ClipboardReadData:
        """클립보드의 글을 읽습니다. 길면 앞부분만 돌려줍니다."""
        text = await self._call("클립보드를 읽지", partial(self._controller.clipboard_text))
        if text is None or text == "":
            return ClipboardReadData()
        is_cut = len(text) > arguments.max_characters
        return ClipboardReadData(
            text=text[: arguments.max_characters],
            total_characters=len(text),
            is_cut=is_cut,
        )

    async def write_clipboard(self, arguments: ClipboardWriteArguments) -> ClipboardWriteData:
        """클립보드의 내용을 받은 글로 바꿉니다."""
        work = partial(self._controller.set_clipboard_text, arguments.text)
        await self._call("클립보드에 넣지", work)
        return ClipboardWriteData(characters=len(arguments.text))
