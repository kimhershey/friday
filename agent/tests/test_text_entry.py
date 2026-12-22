"""
@file test_text_entry.py
@description 받아 적기와 클립보드(HST-CTL-07)가 글을 다듬어 적고, 지켜야 할 것을 지키는지 확인합니다(PC-09).
@module agent.tests.test_text_entry

운영체제 노릇은 가짜 구현이 합니다. 실제 키보드 입력이나 클립보드는 건드리지 않습니다.
"""

import pytest

from agent.control.ports import AppWindow, ControlError, WindowShowState
from agent.control.text_entry import TextEntry, clean_text, is_terminal
from agent.tests.app_fakes import START_FRAME, FakeDesktop
from agent.tests.text_fakes import FakeTextDevice
from shared.protocol.host_control import (
    ClipboardReadArguments,
    ClipboardWriteArguments,
    ControlErrorCode,
    TextTypeArguments,
)


@pytest.fixture
def device() -> FakeTextDevice:
    return FakeTextDevice()


@pytest.fixture
def desktop() -> FakeDesktop:
    return FakeDesktop()


@pytest.fixture
def entry(device: FakeTextDevice, desktop: FakeDesktop) -> TextEntry:
    return TextEntry(device, apps=desktop)


def _front(desktop: FakeDesktop, app_name: str, title: str) -> None:
    """맨 앞의 창을 바꿉니다."""
    desktop.open = [AppWindow(91, 900, app_name, title, is_foreground=True)]


# ── 글 다듬기 ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("내일 회의는 3시", "내일 회의는 3시"),
        ("첫 줄\r\n둘째 줄\r셋째 줄", "첫 줄\n둘째 줄\n셋째 줄"),
        # 탭은 칸을 옮기는 키로 듣는 곳이 많아 빈칸으로 바꿉니다.
        ("이름\t나이", "이름 나이"),
        # 지우기, 벨, 이스케이프 같은 제어 문자는 뺍니다.
        ("가\x08나\x07다\x1b[2J", "가나다[2J"),
        ("웃음 😀", "웃음 😀"),
    ],
)
def test_text_is_cleaned_before_typing(raw: str, cleaned: str) -> None:
    assert clean_text(raw) == cleaned


@pytest.mark.parametrize(
    ("app_name", "expected"),
    [
        ("cmd.exe", True),
        ("powershell.exe", True),
        ("WindowsTerminal.exe", True),
        ("pwsh.exe", True),
        ("wezterm-gui.exe", True),
        ("Notepad.exe", False),
        ("chrome.exe", False),
        ("KakaoTalk.exe", False),
    ],
)
def test_terminals_are_told_apart(app_name: str, expected: bool) -> None:
    assert is_terminal(app_name) is expected


# ── 받아 적기 ─────────────────────────────────────────────


async def test_text_goes_to_the_front_window_and_names_it(
    entry: TextEntry, device: FakeTextDevice
) -> None:
    result = await entry.type(TextTypeArguments(text="내일 회의는 3시"))

    assert device.typed == ["내일 회의는 3시"]
    assert (result.typed_characters, result.line_breaks) == (9, 0)
    assert (result.app_name, result.window_title) == ("chrome.exe", "뉴스 - Chrome")
    # 화면이 표시를 그릴 수 있게 글을 받은 창의 자리도 알립니다.
    assert result.rect == START_FRAME


async def test_line_breaks_are_counted_apart_from_letters(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    _front(desktop, "Notepad.exe", "제목 없음 - 메모장")

    result = await entry.type(TextTypeArguments(text="우유\r\n달걀\t두 판"))

    assert device.typed == ["우유\n달걀 두 판"]
    assert (result.typed_characters, result.line_breaks) == (8, 1)


@pytest.mark.parametrize("app_name", ["cmd.exe", "WindowsTerminal.exe", "powershell.exe"])
async def test_line_breaks_are_never_typed_into_a_terminal(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop, app_name: str
) -> None:
    # 터미널에서는 줄바꿈이 곧 명령 실행이라, 셸 명령의 승인을 비켜 가게 됩니다.
    _front(desktop, app_name, "관리자: 명령 프롬프트")

    with pytest.raises(ControlError, match="줄바꿈이 든 글을 적지 않습니다") as raised:
        await entry.type(TextTypeArguments(text="del /q *.*\n"))

    assert raised.value.code is ControlErrorCode.FAILED
    assert device.typed == []


async def test_a_single_line_can_be_typed_into_a_terminal(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    # 줄바꿈이 없으면 적기만 하고 실행되지 않으므로 받아 적습니다.
    _front(desktop, "cmd.exe", "명령 프롬프트")

    await entry.type(TextTypeArguments(text="git status"))

    assert device.typed == ["git status"]


async def test_nothing_is_typed_when_no_window_is_in_front(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    desktop.open = [AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장")]

    with pytest.raises(ControlError, match="글을 받을 창이 없습니다"):
        await entry.type(TextTypeArguments(text="안녕하세요"))

    assert device.typed == []


async def test_typing_asked_in_the_chat_panel_goes_to_the_window_used_just_before(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    # 대화 판에 글로 시키면 프라이데이의 판이 맨 앞입니다. 바로 전에 쓰던 창을 앞으로 가져와 적습니다.
    desktop.open = [
        AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장"),
        AppWindow(21, 200, "WINWORD.EXE", "보고서.docx - Word"),
    ]
    desktop.own_in_front = True

    result = await entry.type(TextTypeArguments(text="안녕하세요"))

    assert desktop.focused == [31]
    assert device.typed == ["안녕하세요"]
    assert (result.app_name, result.window_title) == ("Notepad.exe", "제목 없음 - 메모장")


async def test_text_goes_to_the_named_program_even_when_another_window_was_used_last(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    # "메모장에 적어 줘"인데 바로 전에 쓰던 창이 Word이면, 메모장을 앞으로 가져와 적습니다.
    desktop.open = [
        AppWindow(21, 200, "WINWORD.EXE", "보고서.docx - Word"),
        AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장"),
    ]
    desktop.own_in_front = True

    result = await entry.type(TextTypeArguments(text="안녕하세요", app_name="메모장"))

    assert desktop.focused == [31]
    assert device.typed == ["안녕하세요"]
    assert (result.app_name, result.window_title) == ("Notepad.exe", "제목 없음 - 메모장")


async def test_nothing_is_typed_when_the_named_program_has_no_window(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    _front(desktop, "WINWORD.EXE", "보고서.docx - Word")

    with pytest.raises(ControlError, match="창이 떠 있지 않아 적지 않았습니다"):
        await entry.type(TextTypeArguments(text="안녕하세요", app_name="메모장"))

    assert device.typed == []


async def test_a_guessed_program_without_a_window_falls_back_to_the_front_window(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    # 사용자의 말에서 짐작한 이름("검색창")은 프로그램이 아닐 수 있어, 창이 없으면 지금 쓰는 창에 적습니다.
    _front(desktop, "chrome.exe", "새 탭 - Chrome")

    result = await entry.type(
        TextTypeArguments(text="날씨", app_name="검색창", app_name_guessed=True)
    )

    assert device.typed == ["날씨"]
    assert result.app_name == "chrome.exe"


async def test_nothing_is_typed_when_the_named_program_cannot_come_to_the_front(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    desktop.open = [
        AppWindow(21, 200, "WINWORD.EXE", "보고서.docx - Word", is_foreground=True),
        AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장"),
    ]
    desktop.can_focus = False

    with pytest.raises(ControlError, match="앞으로 가져오지 못해 적지 않았습니다"):
        await entry.type(TextTypeArguments(text="안녕하세요", app_name="메모장"))

    assert device.typed == []


async def test_a_minimized_window_is_not_the_one_used_just_before(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    desktop.open = [
        AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장"),
        AppWindow(21, 200, "WINWORD.EXE", "보고서.docx - Word"),
    ]
    desktop.states[31] = WindowShowState.MINIMIZED
    desktop.own_in_front = True

    await entry.type(TextTypeArguments(text="안녕하세요"))

    assert desktop.focused == [21]
    assert device.typed == ["안녕하세요"]


async def test_nothing_is_typed_when_the_window_used_before_cannot_come_to_the_front(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    desktop.open = [AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장")]
    desktop.own_in_front = True
    desktop.can_focus = False

    with pytest.raises(ControlError, match="글을 받을 창이 없습니다"):
        await entry.type(TextTypeArguments(text="안녕하세요"))

    assert device.typed == []


async def test_line_breaks_are_not_typed_into_a_terminal_used_just_before(
    entry: TextEntry, device: FakeTextDevice, desktop: FakeDesktop
) -> None:
    desktop.open = [AppWindow(91, 900, "cmd.exe", "명령 프롬프트")]
    desktop.own_in_front = True

    with pytest.raises(ControlError, match="줄바꿈이 든 글을 적지 않습니다"):
        await entry.type(TextTypeArguments(text="del /q *.*\n"))

    assert device.typed == []


@pytest.mark.parametrize("text", ["   ", "\x08\x07", "\r\n"])
async def test_text_with_no_letters_is_refused(
    entry: TextEntry, device: FakeTextDevice, text: str
) -> None:
    with pytest.raises(ControlError, match="적을 글자가 없습니다"):
        await entry.type(TextTypeArguments(text=text))

    assert device.typed == []


async def test_typing_failure_is_reported_with_its_reason(
    entry: TextEntry, device: FakeTextDevice
) -> None:
    # 관리자 권한으로 뜬 창에는 Windows가 입력을 막습니다.
    device.failure = PermissionError(5, "액세스가 거부되었습니다")

    with pytest.raises(
        ControlError, match="글을 적지 못했습니다: 액세스가 거부되었습니다"
    ) as raised:
        await entry.type(TextTypeArguments(text="안녕하세요"))

    assert raised.value.code is ControlErrorCode.FAILED


async def test_without_window_information_it_still_types(device: FakeTextDevice) -> None:
    result = await TextEntry(device).type(TextTypeArguments(text="메모"))

    assert device.typed == ["메모"]
    assert (result.app_name, result.window_title, result.rect) == (None, None, None)


# ── 클립보드 ──────────────────────────────────────────────


async def test_clipboard_text_is_read(entry: TextEntry, device: FakeTextDevice) -> None:
    device.clipboard = "복사해 둔 글"

    result = await entry.read_clipboard(ClipboardReadArguments())

    assert (result.text, result.total_characters, result.is_cut) == ("복사해 둔 글", 7, False)


async def test_long_clipboard_text_is_cut_and_says_so(
    entry: TextEntry, device: FakeTextDevice
) -> None:
    device.clipboard = "가" * 50

    result = await entry.read_clipboard(ClipboardReadArguments(max_characters=20))

    assert (result.text, result.total_characters, result.is_cut) == ("가" * 20, 50, True)


@pytest.mark.parametrize("content", [None, ""])
async def test_clipboard_without_text_is_reported_as_none(
    entry: TextEntry, device: FakeTextDevice, content: str | None
) -> None:
    device.clipboard = content

    result = await entry.read_clipboard(ClipboardReadArguments())

    assert (result.text, result.total_characters) == (None, 0)


async def test_clipboard_is_replaced_with_the_text_as_given(
    entry: TextEntry, device: FakeTextDevice
) -> None:
    device.clipboard = "전에 있던 글"

    # 클립보드에는 탭과 줄바꿈도 그대로 넣습니다(표를 붙여 넣을 수 있게).
    result = await entry.write_clipboard(ClipboardWriteArguments(text="이름\t나이\n철수\t20"))

    assert device.clipboard == "이름\t나이\n철수\t20"
    assert result.characters == 11


async def test_clipboard_failure_is_reported_with_its_reason(
    entry: TextEntry, device: FakeTextDevice
) -> None:
    device.failure = OSError(1418, "스레드에 열려 있는 클립보드가 없습니다")

    with pytest.raises(ControlError, match="클립보드를 읽지 못했습니다"):
        await entry.read_clipboard(ClipboardReadArguments())
    with pytest.raises(ControlError, match="클립보드에 넣지 못했습니다"):
        await entry.write_clipboard(ClipboardWriteArguments(text="글"))
