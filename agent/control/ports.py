"""
@file ports.py
@description PC 제어와 조회(HST-CTL) — 명령을 실제로 수행하는 쪽의 약속과 실패를 알리는 오류입니다.
@module agent.control.ports
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from shared.protocol.host_control import (
    ControlErrorCode,
    FileChangeData,
    FileCreateArguments,
    FileDeleteArguments,
    FileInspectData,
    FileSearchArguments,
    FileSearchData,
    FileTransferArguments,
    MediaAction,
    PowerAction,
    ScreenRect,
    ShellRunArguments,
    ShellRunData,
    SystemStatusData,
)
from shared.protocol.host_document import DocumentRenderArguments, DocumentRenderData
from shared.protocol.host_input import PointerButton


class ControlError(Exception):
    """명령을 하지 못했을 때의 오류. 까닭은 백엔드를 거쳐 모델과 사용자에게 전해집니다."""

    def __init__(self, code: ControlErrorCode, detail: str) -> None:
        """
        @param code: 까닭의 종류
        @param detail: 사람이 읽는 까닭. 비밀 값은 넣지 않습니다.
        """
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class SystemProbe(Protocol):
    """PC의 상태를 읽는 쪽의 약속(HST-CTL-04)."""

    async def read_status(self, process_limit: int) -> SystemStatusData:
        """
        CPU, 메모리, 디스크, 네트워크, 실행 중인 프로그램의 지금 상태를 읽습니다.

        @param process_limit: 많이 쓰는 순서로 알려 줄 프로그램의 수
        @returns: PC의 지금 상태
        """
        ...


class FileManager(Protocol):
    """
    파일과 폴더를 찾고, 열고, 만들고, 옮기고, 지우는 쪽의 약속(HST-CTL-03).

    경로는 절대 경로이거나 `~`로 시작해야 합니다. 바꾸는 동작은 시스템 폴더를 건드리지 않고,
    이미 있는 것을 덮어쓰지 않습니다. 하지 못하면 `ControlError`를 냅니다.
    """

    async def search(self, arguments: FileSearchArguments) -> FileSearchData:
        """이름으로 파일과 폴더를 찾습니다."""
        ...

    async def inspect(self, path: str) -> FileInspectData:
        """경로가 가리키는 것이 있는지, 폴더인지, 파일이 몇 개인지 알아봅니다. 아무것도 바꾸지 않습니다."""
        ...

    async def open(self, path: str) -> FileChangeData:
        """파일이나 폴더를 기본 프로그램으로 엽니다."""
        ...

    async def create(self, arguments: FileCreateArguments) -> FileChangeData:
        """새 폴더나 글 파일을 만듭니다."""
        ...

    async def move(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 옮기거나 이름을 바꿉니다."""
        ...

    async def copy(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 복사합니다."""
        ...

    async def delete(self, arguments: FileDeleteArguments) -> FileChangeData:
        """파일이나 폴더를 휴지통으로 옮기거나 영구히 지웁니다."""
        ...


class DocumentRenderer(Protocol):
    """
    그림 파일과 PDF를 한 쪽씩 그림과 글로 꺼내는 쪽의 약속(HST-CTL-03, VI-03).

    파일을 읽기만 합니다. 하지 못하면 `ControlError`를 냅니다.
    """

    async def render(self, arguments: DocumentRenderArguments) -> DocumentRenderData:
        """파일의 한 쪽을 그림과 글로 꺼냅니다."""
        ...


class ShellRunner(Protocol):
    """셸 명령을 돌리는 쪽의 약속(HST-CTL-06)."""

    async def run(self, arguments: ShellRunArguments) -> ShellRunData:
        """
        명령을 돌리고 끝날 때까지 기다려 출력과 종료 코드를 돌려줍니다.

        시간이 지나거나 그만두라는 요청을 받으면 명령과 그 명령이 띄운 프로세스를 모두 끝냅니다.

        @raises ControlError: 셸을 찾지 못했거나 폴더가 없어 시작하지 못했을 때
        """
        ...


@dataclass(frozen=True)
class InstalledApp:
    """
    설치된 프로그램 하나.

    @param name: 시작 메뉴에 보이는 이름
    @param launch_id: 실행할 때 쓰는 식별 값(운영체제마다 다름)
    """

    name: str
    launch_id: str


@dataclass(frozen=True)
class AppWindow:
    """
    화면에 떠 있는 창 하나.

    @param handle: 창의 식별 값
    @param pid: 창을 가진 프로세스의 번호
    @param app_name: 같은 프로그램의 창을 묶는 이름(보통 실행 파일의 이름)
    @param title: 창의 제목
    @param is_foreground: 지금 맨 앞에 있는 창인지
    @param can_kill: 강제로 끝내도 되는 프로세스인지(여러 앱의 창을 대신 띄우는 프로세스는 안 됨)
    """

    handle: int
    pid: int
    app_name: str
    title: str
    is_foreground: bool = False
    can_kill: bool = True


class WindowShowState(StrEnum):
    """창이 지금 어떤 모양으로 떠 있는지."""

    NORMAL = "normal"
    MINIMIZED = "minimized"
    MAXIMIZED = "maximized"


class AppController(Protocol):
    """
    프로그램과 창을 운영체제에서 다루는 쪽의 약속(HST-CTL-02).

    모든 동작은 잠깐 막힐 수 있어, 부르는 쪽이 다른 스레드에서 부릅니다.
    창의 자리는 모든 모니터를 잇는 하나의 좌표계(실제 화소)로 주고받습니다.
    """

    def installed(self) -> list[InstalledApp]:
        """설치된 프로그램의 목록을 모읍니다."""
        ...

    def launch(self, app: InstalledApp) -> None:
        """프로그램을 실행합니다."""
        ...

    def windows(self) -> list[AppWindow]:
        """화면에 떠 있는 창을 앞에 있는 것부터 내줍니다."""
        ...

    def is_own_foreground(self) -> bool:
        """맨 앞의 창이 프라이데이가 띄운 것(이 프로세스나 그 자식 프로세스의 창)인지 봅니다."""
        ...

    def focus(self, window: AppWindow) -> bool:
        """창을 맨 앞으로 가져옵니다. 가져왔으면 True."""
        ...

    def request_close(self, window: AppWindow) -> None:
        """창에 닫으라고 알립니다. 프로그램은 저장할지 물을 수 있습니다."""
        ...

    def kill(self, pid: int) -> None:
        """프로세스를 강제로 끝냅니다."""
        ...

    def show_state(self, window: AppWindow) -> WindowShowState:
        """창이 보통인지, 최소화나 최대화돼 있는지 봅니다."""
        ...

    def set_show_state(self, window: AppWindow, state: WindowShowState) -> None:
        """창을 최소화하거나, 최대화하거나, 보통 크기로 되돌립니다."""
        ...

    def frame(self, window: AppWindow) -> ScreenRect:
        """창의 눈에 보이는 테두리의 자리와 크기를 내줍니다."""
        ...

    def move(self, window: AppWindow, rect: ScreenRect) -> None:
        """창의 눈에 보이는 테두리가 주어진 자리와 크기가 되게 옮깁니다."""
        ...

    def work_areas(self) -> list[ScreenRect]:
        """모니터마다 작업 표시줄을 뺀 자리를 내줍니다. 주 모니터가 먼저입니다."""
        ...


class RadioKind(StrEnum):
    """켜고 끄는 무선 장치의 종류."""

    WIFI = "wifi"
    BLUETOOTH = "bluetooth"


class SettingsController(Protocol):
    """
    시스템 설정을 운영체제에서 읽고 바꾸는 쪽의 약속(HST-CTL-04, PC-03).

    읽는 동작은 이 PC에서 알 수 없으면(장치가 없거나 지원하지 않음) None을 내줍니다.
    모든 동작은 잠깐 막힐 수 있어, 부르는 쪽이 다른 스레드에서 부릅니다.
    """

    def volume(self) -> tuple[int, bool] | None:
        """기본 출력 장치의 음량(0~100)과 음소거 여부를 읽습니다."""
        ...

    def set_volume(self, level: int) -> None:
        """기본 출력 장치의 음량을 정합니다."""
        ...

    def set_muted(self, muted: bool) -> None:
        """기본 출력 장치를 음소거하거나 풉니다."""
        ...

    def brightness(self) -> int | None:
        """화면 밝기(0~100)를 읽습니다."""
        ...

    def set_brightness(self, level: int) -> None:
        """화면 밝기를 정합니다."""
        ...

    def radio(self, kind: RadioKind) -> bool | None:
        """무선 장치가 켜져 있는지 읽습니다."""
        ...

    def set_radio(self, kind: RadioKind, on: bool) -> None:
        """무선 장치를 켜거나 끕니다."""
        ...


class MediaController(Protocol):
    """재생 중인 미디어를 운영체제에서 다루는 쪽의 약속(HST-CTL-02, PC-08)."""

    def press(self, action: MediaAction) -> None:
        """미디어 키를 한 번 누릅니다."""
        ...


class PowerController(Protocol):
    """전원 동작을 운영체제에 시키는 쪽의 약속(HST-CTL-05, PW-01)."""

    def supports(self, action: PowerAction) -> bool:
        """이 PC에서 할 수 있는 동작인지(예: 최대 절전이 꺼져 있으면 False)."""
        ...

    def perform(self, action: PowerAction) -> None:
        """
        전원 동작을 합니다. 프로그램을 강제로 닫지 않습니다.

        @raises OSError: 운영체제가 하지 못하게 했을 때
        """
        ...


class IdleProbe(Protocol):
    """사용자가 PC를 쓰지 않은 시간을 운영체제에 묻는 쪽의 약속(HST-CTL-05, PW-04)."""

    def idle_seconds(self) -> float:
        """
        키보드와 마우스를 마지막으로 쓴 뒤로 흐른 시간(초).

        @raises OSError: 운영체제가 알려 주지 않았을 때
        """
        ...


class TextController(Protocol):
    """지금 쓰는 창에 글을 적고 클립보드를 다루는 쪽의 약속(HST-CTL-07, PC-09)."""

    def type_text(self, text: str) -> None:
        """
        지금 쓰는 창의 커서 자리에 글을 적습니다.

        줄바꿈(\\n)은 보내기나 확인으로 듣는 Enter가 아니라 줄만 바꾸는 키로 넣습니다.

        @raises OSError: 운영체제가 글을 넣지 못하게 했을 때(권한이 더 높은 창 등)
        """
        ...

    def clipboard_text(self) -> str | None:
        """클립보드의 글을 읽습니다. 비었거나 글이 아닌 것이 들어 있으면 None."""
        ...

    def set_clipboard_text(self, text: str) -> None:
        """클립보드의 내용을 이 글로 바꿉니다."""
        ...


class InputDevice(Protocol):
    """
    마우스와 키보드 입력을 운영체제에 넣는 쪽의 약속(HST-CTL-07).

    입력은 이동, 버튼 누름, 버튼 놓음, 휠, 키 누름, 키 놓음의 기본 동작으로 나눠 둡니다(PRE-01).
    이 약속은 입력 출구(`InputExit`)만 부릅니다. 자리는 모든 모니터를 잇는 하나의 좌표계(실제 화소)입니다.
    """

    def move_pointer(self, x: int, y: int) -> None:
        """
        마우스를 화면 위의 자리로 옮깁니다.

        @raises OSError: 운영체제가 입력을 넣지 못하게 했을 때(권한이 더 높은 창 등)
        """
        ...

    def press_button(self, button: PointerButton) -> None:
        """마우스의 버튼을 누릅니다. 놓을 때까지 눌려 있습니다."""
        ...

    def release_button(self, button: PointerButton) -> None:
        """마우스의 버튼을 놓습니다."""
        ...

    def turn_wheel(self, notches: int) -> None:
        """휠을 굴립니다. 양수는 위로, 음수는 아래로."""
        ...

    def press_key(self, key: str) -> None:
        """키를 누릅니다(`shared.protocol.host_input.INPUT_KEYS`의 이름). 놓을 때까지 눌려 있습니다."""
        ...

    def release_key(self, key: str) -> None:
        """키를 놓습니다."""
        ...
