"""
@file host_control.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 PC 제어와 조회를 시키는 메시지입니다(IF-03).
@module shared.protocol.host_control

백엔드가 명령 하나를 요청으로 보내면, 호스트 에이전트는 그 요청의 식별 값을 `reply_to`에 적어 결과를 답합니다.
명령마다 인자와 결과의 모양을 여기에 두어 양쪽이 같은 모델로 검증합니다. 새 명령은 이름과 모델을 더합니다.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# 백엔드 → 호스트 에이전트
KIND_CONTROL_REQUEST = "control.request"
KIND_CONTROL_CANCEL = "control.cancel"
# 호스트 에이전트 → 백엔드
KIND_CONTROL_RESULT = "control.result"

# 자기소개에 적는 기능 이름. PC 제어와 조회 명령을 받을 수 있음(HST-CTL-01).
CAPABILITY_CONTROL = "control"

# 명령 이름.
COMMAND_SYSTEM_STATUS = "system.status"
COMMAND_FILES_SEARCH = "files.search"
COMMAND_FILES_INSPECT = "files.inspect"
COMMAND_FILES_OPEN = "files.open"
COMMAND_FILES_CREATE = "files.create"
COMMAND_FILES_MOVE = "files.move"
COMMAND_FILES_COPY = "files.copy"
COMMAND_FILES_DELETE = "files.delete"
COMMAND_SHELL_RUN = "shell.run"
COMMAND_APPS_LIST = "apps.list"
COMMAND_APPS_RUNNING = "apps.running"
COMMAND_APPS_LAUNCH = "apps.launch"
COMMAND_APPS_FOCUS = "apps.focus"
COMMAND_APPS_CLOSE = "apps.close"
COMMAND_WINDOWS_ARRANGE = "windows.arrange"
COMMAND_MEDIA_CONTROL = "media.control"
COMMAND_SETTINGS_GET = "settings.get"
COMMAND_SETTINGS_SET = "settings.set"
COMMAND_POWER_RUN = "power.run"
COMMAND_INPUT_IDLE = "input.idle"
COMMAND_TEXT_TYPE = "text.type"
COMMAND_CLIPBOARD_READ = "clipboard.read"
COMMAND_CLIPBOARD_WRITE = "clipboard.write"

_CommandName = Annotated[str, Field(min_length=1, max_length=64)]
_Bytes = Annotated[int, Field(ge=0)]
_Percent = Annotated[float, Field(ge=0)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ControlErrorCode(StrEnum):
    """명령을 하지 못한 까닭의 종류."""

    # 이 호스트 에이전트(운영체제)가 할 수 없는 명령.
    UNSUPPORTED = "unsupported"
    # 인자의 모양이 명령과 맞지 않음.
    INVALID_ARGUMENTS = "invalid_arguments"
    # 하다가 실패함. 까닭은 detail에 적습니다.
    FAILED = "failed"
    # 시간 제한을 넘김.
    TIMED_OUT = "timed_out"
    # 백엔드가 그만두라고 함.
    CANCELLED = "cancelled"


class ControlRequest(_Message):
    """
    백엔드가 호스트 에이전트에 시키는 명령 하나.

    권한 등급의 판정과 승인은 백엔드의 도구 게이트웨이가 이미 마쳤습니다.

    @param command: 명령 이름(COMMAND_ 값)
    @param arguments: 명령의 인자. 명령마다 정해 둔 모델로 검증합니다.
    @param timeout_seconds: 이 시간 안에 끝내지 못하면 그만두고 timed_out으로 답합니다.
    """

    command: _CommandName
    arguments: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: Annotated[float, Field(gt=0, le=3600)]


class ControlCancel(_Message):
    """
    하고 있는 명령을 그만두라는 요청. 사용자가 멈추라고 했을 때 보냅니다(AG-03).

    @param request_id: 그만둘 요청의 식별 값
    """

    request_id: Annotated[str, Field(min_length=1, max_length=64)]


class ControlResult(_Message):
    """
    명령의 결과. 봉투의 `reply_to`에 요청의 식별 값을 적어 보냅니다.

    @param ok: 해냈는지
    @param data: 결과. 명령마다 정해 둔 모델의 모양입니다.
    @param error_code: 하지 못했을 때 까닭의 종류
    @param error_detail: 하지 못했을 때 사람이 읽는 까닭. 비밀 값은 넣지 않습니다.
    """

    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: ControlErrorCode | None = None
    error_detail: str | None = None


# ── system.status: PC의 상태 조회 (PC-05, HST-CTL-04) ─────────


class SystemStatusArguments(_Message):
    """
    @param process_limit: 많이 쓰는 순서로 알려 줄 프로그램의 수
    """

    process_limit: Annotated[int, Field(ge=1, le=20)] = 5


class ProcessUsage(_Message):
    """
    실행 중인 프로그램 하나가 쓰는 자원.

    같은 이름의 프로세스는 하나로 묶어 더합니다(브라우저처럼 여러 프로세스로 도는 프로그램).

    @param name: 프로그램의 이름
    @param pid: 묶은 것 가운데 메모리를 가장 많이 쓰는 프로세스의 번호
    @param process_count: 같은 이름으로 묶은 프로세스의 수
    @param cpu_percent: CPU 사용률의 합(코어 하나를 다 쓰면 100)
    @param memory_bytes: 쓰는 메모리의 합
    """

    name: str
    pid: int
    process_count: Annotated[int, Field(ge=1)] = 1
    cpu_percent: _Percent
    memory_bytes: _Bytes


class DiskUsage(_Message):
    """
    디스크 하나의 사용량.

    @param mount: 드라이브나 마운트 위치(예: C:\\)
    @param total_bytes: 전체 크기
    @param used_bytes: 쓴 크기
    """

    mount: str
    total_bytes: _Bytes
    used_bytes: _Bytes


class SystemStatusData(_Message):
    """
    PC의 지금 상태.

    @param cpu_percent: 전체 CPU 사용률(0~100)
    @param cpu_count: 논리 코어의 수
    @param memory_total_bytes: 전체 메모리
    @param memory_used_bytes: 쓰고 있는 메모리
    @param disks: 디스크별 사용량
    @param network_sent_bytes_per_second: 잰 동안의 보내는 속도
    @param network_received_bytes_per_second: 잰 동안의 받는 속도
    @param process_count: 실행 중인 프로세스의 수
    @param top_by_memory: 메모리를 많이 쓰는 프로그램(많은 순서)
    @param top_by_cpu: CPU를 많이 쓰는 프로그램(많은 순서)
    """

    cpu_percent: _Percent
    cpu_count: Annotated[int, Field(ge=1)]
    memory_total_bytes: _Bytes
    memory_used_bytes: _Bytes
    disks: list[DiskUsage] = Field(default_factory=list)
    network_sent_bytes_per_second: _Percent = 0
    network_received_bytes_per_second: _Percent = 0
    process_count: Annotated[int, Field(ge=0)] = 0
    top_by_memory: list[ProcessUsage] = Field(default_factory=list)
    top_by_cpu: list[ProcessUsage] = Field(default_factory=list)


# ── files.*: 파일과 폴더 (PC-02, HST-CTL-03) ───────────────────
#
# 경로는 절대 경로이거나 `~`(사용자 폴더)로 시작합니다. 호스트 에이전트는 실제 위치로 푼 뒤
# 시스템 폴더를 바꾸는 명령을 거부합니다(`shared.domain.protected_paths`).

# 경로 하나의 최대 길이.
PATH_MAX_CHARACTERS = 1024
# 새 글 파일에 넣을 수 있는 글의 최대 길이.
FILE_TEXT_MAX_CHARACTERS = 100_000

_Path = Annotated[str, Field(min_length=1, max_length=PATH_MAX_CHARACTERS)]
_Count = Annotated[int, Field(ge=0)]


class FileKind(StrEnum):
    """찾을 것의 종류."""

    ANY = "any"
    FILE = "file"
    FOLDER = "folder"


class FileSearchArguments(_Message):
    """
    @param query: 이름에 들어 있는 글. `*`나 `?`가 있으면 그 모양에 맞는 이름을 찾습니다.
    @param root: 찾기 시작할 폴더. 비우면 사용자 폴더
    @param kind: 파일만, 폴더만, 둘 다
    @param limit: 돌려줄 결과의 수
    """

    query: Annotated[str, Field(min_length=1, max_length=200)]
    root: _Path | None = None
    kind: FileKind = FileKind.ANY
    limit: Annotated[int, Field(ge=1, le=100)] = 20


class FileEntry(_Message):
    """
    파일이나 폴더 하나.

    @param path: 절대 경로
    @param is_folder: 폴더인지
    @param size_bytes: 파일의 크기. 폴더는 0
    @param modified_at: 마지막으로 바뀐 시각(UTC)
    """

    path: str
    is_folder: bool
    size_bytes: _Bytes = 0
    modified_at: datetime


class FileSearchData(_Message):
    """
    @param root: 찾기 시작한 폴더의 절대 경로
    @param items: 찾은 것(얕은 폴더의 것부터)
    @param is_truncated: 더 있는데 정한 수나 시간에서 멈췄는지
    """

    root: str
    items: list[FileEntry] = Field(default_factory=list)
    is_truncated: bool = False


class FilePathArguments(_Message):
    """
    @param path: 대상의 경로
    """

    path: _Path


class FileInspectData(_Message):
    """
    경로가 가리키는 것의 지금 모습. 승인을 묻기 전에 대상을 알아보는 데 씁니다.

    @param path: 실제 위치로 푼 절대 경로
    @param exists: 있는지
    @param is_folder: 폴더인지
    @param file_count: 파일의 수. 폴더면 그 안의 파일을 모두 셉니다(많으면 세다 멈춥니다).
    @param is_count_capped: 파일이 많아 세다 멈췄는지
    @param size_bytes: 파일의 크기. 폴더는 0
    """

    path: str
    exists: bool
    is_folder: bool = False
    file_count: _Count = 0
    is_count_capped: bool = False
    size_bytes: _Bytes = 0


class FileCreateArguments(_Message):
    """
    @param path: 만들 폴더나 파일의 경로. 이미 있으면 만들지 않습니다.
    @param is_folder: 폴더를 만들지
    @param text: 파일에 넣을 글. 폴더에는 쓰지 않습니다.
    """

    path: _Path
    is_folder: bool = False
    text: Annotated[str, Field(max_length=FILE_TEXT_MAX_CHARACTERS)] = ""


class FileTransferArguments(_Message):
    """
    옮기기(이름 바꾸기 포함)와 복사하기의 인자.

    @param source: 원래 경로
    @param destination: 새 경로. 이미 있는 폴더이면 그 안에 같은 이름으로 둡니다. 같은 이름이 있으면 하지 않습니다.
    """

    source: _Path
    destination: _Path


class FileDeleteArguments(_Message):
    """
    @param path: 지울 파일이나 폴더의 경로
    @param permanent: 휴지통을 거치지 않고 영구히 지울지
    """

    path: _Path
    permanent: bool = False


class FileChangeData(_Message):
    """
    파일을 바꾼 결과.

    @param path: 결과가 놓인 절대 경로(지웠으면 지운 경로)
    @param file_count: 작업한 파일의 수
    """

    path: str
    file_count: _Count = 0


# ── shell.run: 셸 명령 (PC-04, HST-CTL-06) ─────────────────────
#
# Windows에서는 PowerShell로, 그 밖에서는 sh로 돌립니다. 입력을 기다리는 명령은 입력 없이 끝납니다.

# 명령 하나의 최대 길이.
SHELL_COMMAND_MAX_CHARACTERS = 8000
# 명령 하나에 줄 수 있는 가장 긴 시간(초).
SHELL_MAX_SECONDS = 600.0
# 표준 출력과 오류 출력 각각에서 돌려주는 최대 길이. 넘으면 앞과 뒤만 남깁니다.
SHELL_OUTPUT_MAX_CHARACTERS = 3500


class ShellRunArguments(_Message):
    """
    @param command: 셸에 그대로 넘길 명령
    @param working_directory: 명령을 돌릴 폴더. 비우면 사용자 폴더
    @param seconds: 이 시간이 지나면 명령을 끝내고 그때까지의 출력을 돌려줍니다.
    """

    command: Annotated[str, Field(min_length=1, max_length=SHELL_COMMAND_MAX_CHARACTERS)]
    working_directory: _Path | None = None
    seconds: Annotated[float, Field(gt=0, le=SHELL_MAX_SECONDS)] = 60.0


class ShellRunData(_Message):
    """
    @param shell_name: 명령을 돌린 셸의 이름(예: powershell, sh)
    @param working_directory: 명령을 돌린 폴더의 절대 경로
    @param exit_code: 종료 코드. 시간이 지나 끝냈으면 None
    @param stdout: 표준 출력
    @param stderr: 오류 출력
    @param is_output_cut: 출력이 길어 가운데를 뺐는지
    @param is_timed_out: 시간이 지나 끝냈는지
    @param seconds: 걸린 시간(초)
    """

    shell_name: str
    working_directory: str
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    is_output_cut: bool = False
    is_timed_out: bool = False
    seconds: Annotated[float, Field(ge=0)] = 0.0


# ── apps.*: 프로그램 실행, 전환, 종료 (PC-01, HST-CTL-02) ───────
#
# 이름은 사용자가 말한 그대로 보냅니다. 호스트 에이전트가 설치 목록과 별칭에서 찾고,
# 맞는 것이 여럿이면 고르지 않고 후보를 돌려줍니다.

APP_NAME_MAX_CHARACTERS = 100
_AppName = Annotated[str, Field(min_length=1, max_length=APP_NAME_MAX_CHARACTERS)]


class AppActionStatus(StrEnum):
    """프로그램 동작의 결과."""

    DONE = "done"
    # 맞는 프로그램이 여럿이라 하지 않았습니다. 후보를 함께 돌려줍니다.
    AMBIGUOUS = "ambiguous"
    # 맞는 프로그램이 없습니다(설치되지 않았거나 실행 중이 아님).
    NOT_FOUND = "not_found"
    # 닫으라고 했지만 창이 남아 있습니다(저장할지 묻는 중일 수 있음).
    STILL_OPEN = "still_open"
    # 창의 제목에 든 말로 창 하나를 고르지 못했습니다. 후보는 창의 제목입니다.
    WHICH_WINDOW = "which_window"


class AppListArguments(_Message):
    """
    @param query: 이름에 들어 있는 말. 비우면 모두
    @param limit: 돌려줄 이름의 수
    """

    query: Annotated[str, Field(max_length=APP_NAME_MAX_CHARACTERS)] | None = None
    limit: Annotated[int, Field(ge=1, le=200)] = 50


class AppListData(_Message):
    """
    @param names: 설치된 프로그램의 이름(가나다순)
    @param total: 맞는 프로그램의 전체 수
    """

    names: list[str] = Field(default_factory=list)
    total: _Count = 0


class RunningApp(_Message):
    """
    실행 중이고 창이 있는 프로그램 하나.

    @param name: 프로그램의 이름(실행 파일의 이름이나 창의 이름)
    @param title: 맨 앞에 있는 창의 제목
    @param window_count: 창의 수
    @param is_foreground: 지금 쓰고 있는(맨 앞의) 프로그램인지
    @param window_titles: 창이 여럿일 때 창마다의 제목(앞에 있는 것부터). 하나면 비웁니다.
    """

    name: str
    title: str
    window_count: Annotated[int, Field(ge=1)] = 1
    is_foreground: bool = False
    window_titles: list[str] = Field(default_factory=list)


class NoArguments(_Message):
    """인자가 없는 명령의 인자."""


class AppRunningData(_Message):
    """
    @param apps: 창이 있는 실행 중인 프로그램(앞에 있는 것부터)
    """

    apps: list[RunningApp] = Field(default_factory=list)


class AppNameArguments(_Message):
    """
    @param name: 사용자가 말한 프로그램의 이름
    @param reuses_running: 실행에서만 봅니다. 그 프로그램이 이미 떠 있으면 새로 실행하지 않고 그 창을 앞으로
        가져올지
    """

    name: _AppName
    reuses_running: bool = False


class AppCloseArguments(_Message):
    """
    @param name: 사용자가 말한 프로그램의 이름
    @param force: 저장을 묻지 않고 강제로 끝낼지
    """

    name: _AppName
    force: bool = False


class ScreenRect(_Message):
    """
    화면 위의 네모 하나. 모든 모니터를 잇는 하나의 좌표계(실제 화소)로 적습니다.

    @param left: 왼쪽 끝의 가로 자리
    @param top: 위쪽 끝의 세로 자리
    @param width: 너비
    @param height: 높이
    """

    left: int
    top: int
    width: _Count
    height: _Count


class AppActionData(_Message):
    """
    @param status: 어떻게 끝났는지
    @param name: 찾은 프로그램의 이름. 찾지 못했으면 None
    @param candidates: 맞는 것이 여럿일 때의 후보
    @param window_count: 동작한 창의 수(닫기에서 남아 있으면 남은 창의 수)
    @param rect: 동작한 창의 자리와 크기. 알 수 있을 때만 적습니다.
    @param window_title: 동작한 창의 제목. 화면의 "조작 중" 표시에 씁니다. 알 수 있을 때만 적습니다.
    @param other_windows: 같은 프로그램의 다른 창의 제목(창 하나에만 했을 때). 다른 창을 고르게 알립니다.
    @param monitor: 창이 놓인 모니터의 번호(1이 주 모니터). 모니터를 옮겼을 때만 적습니다.
    @param was_running: 실행에서, 이미 떠 있던 창을 앞으로 가져오기만 했는지
    """

    status: AppActionStatus
    name: str | None = None
    candidates: list[str] = Field(default_factory=list)
    window_count: _Count = 0
    rect: ScreenRect | None = None
    window_title: str | None = None
    other_windows: list[str] = Field(default_factory=list)
    monitor: Annotated[int, Field(ge=1)] | None = None
    was_running: bool = False


class WindowPlacement(StrEnum):
    """창을 어떻게 둘지."""

    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    # 최소화하거나 최대화한 창을 원래 크기로 되돌립니다.
    RESTORE = "restore"
    LEFT = "left"
    RIGHT = "right"
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"
    # 화면의 위쪽 절반, 아래쪽 절반.
    TOP = "top"
    BOTTOM = "bottom"
    # 크기는 그대로 두고 화면의 가운데로 옮깁니다.
    CENTER = "center"
    NEXT_MONITOR = "next_monitor"
    PREVIOUS_MONITOR = "previous_monitor"
    # monitor에 적은 번호의 모니터로 옮깁니다(1이 주 모니터).
    MONITOR = "monitor"
    # 모든 창을 내려 바탕 화면을 보입니다. 창의 이름은 쓰지 않습니다.
    MINIMIZE_ALL = "minimize_all"


# 창을 옮길 수 있는 모니터 번호의 끝. 실제로 없는 번호는 호스트 에이전트가 알려 줍니다.
MONITOR_NUMBER_MAX = 16


class WindowArrangeArguments(_Message):
    """
    @param name: 사용자가 말한 프로그램의 이름. 비우면 지금 쓰는(맨 앞의) 창
    @param placement: 창을 어떻게 둘지
    @param window: 창의 제목에 든 말. 프로그램의 창이 여럿일 때 그 가운데 하나를 고릅니다.
        이름 없이 적으면 모든 창의 제목에서 찾습니다.
    @param monitor: 옮겨 갈 모니터의 번호(1이 주 모니터). placement가 monitor면 그 모니터로 옮기기만 하고,
        다른 배치(최대화, 왼쪽 절반, 가운데 같은 것)면 그 모니터로 옮긴 뒤 그 모니터에서 그렇게 둡니다.
        다음과 이전 모니터, 모든 창 내리기에서는 쓰지 않습니다.
    """

    name: _AppName | None = None
    placement: WindowPlacement
    window: _AppName | None = None
    monitor: Annotated[int, Field(ge=1, le=MONITOR_NUMBER_MAX)] | None = None

    @model_validator(mode="after")
    def _monitor_for_monitor_placement(self) -> Self:
        """모니터의 번호로 옮길 때는 번호가 있어야 합니다."""
        if self.placement is WindowPlacement.MONITOR and self.monitor is None:
            raise ValueError("모니터의 번호가 없습니다")
        return self


class MediaAction(StrEnum):
    """재생 중인 미디어에 하는 동작(키보드의 미디어 키와 같음)."""

    PLAY_PAUSE = "play_pause"
    NEXT = "next"
    PREVIOUS = "previous"
    STOP = "stop"


class MediaControlArguments(_Message):
    """
    @param action: 미디어에 하는 동작
    """

    action: MediaAction


class MediaControlData(_Message):
    """
    @param action: 누른 미디어 키. 재생 중인 것이 있었는지는 알 수 없습니다.
    """

    action: MediaAction


class SystemSetting(StrEnum):
    """바꿀 수 있는 시스템 설정(PC-03)."""

    VOLUME = "volume"
    MUTE = "mute"
    BRIGHTNESS = "brightness"
    WIFI = "wifi"
    BLUETOOTH = "bluetooth"


# 크기로 정하는 설정(0~100)과 켜고 끄는 설정.
LEVEL_SETTINGS: frozenset[SystemSetting] = frozenset(
    {SystemSetting.VOLUME, SystemSetting.BRIGHTNESS}
)
SETTING_LEVEL_MAX = 100
_Level = Annotated[int, Field(ge=0, le=SETTING_LEVEL_MAX)]


class SystemSettingsData(_Message):
    """
    시스템 설정의 지금 상태. 이 PC에서 알 수 없는 것은 None입니다(장치가 없거나 지원하지 않음).

    @param volume: 음량(0~100)
    @param is_muted: 음소거인지
    @param brightness: 화면 밝기(0~100)
    @param wifi_on: Wi-Fi가 켜져 있는지
    @param bluetooth_on: 블루투스가 켜져 있는지
    """

    volume: _Level | None = None
    is_muted: bool | None = None
    brightness: _Level | None = None
    wifi_on: bool | None = None
    bluetooth_on: bool | None = None


class SystemSettingArguments(_Message):
    """
    시스템 설정 하나를 바꾸는 인자.

    음량과 밝기는 `level`(정할 값)이나 `change`(더하거나 뺄 값) 가운데 하나를,
    음소거·Wi-Fi·블루투스는 `on`을 줍니다.

    @param setting: 바꿀 설정
    @param level: 정할 값(0~100)
    @param change: 지금 값에 더할 값(-100~100)
    @param on: 켤지 끌지
    """

    setting: SystemSetting
    level: _Level | None = None
    change: Annotated[int, Field(ge=-SETTING_LEVEL_MAX, le=SETTING_LEVEL_MAX)] | None = None
    on: bool | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        """설정의 종류에 맞는 값만 왔는지 봅니다."""
        has_level = self.level is not None
        has_change = self.change is not None
        if self.setting in LEVEL_SETTINGS:
            if has_level == has_change or self.on is not None:
                raise ValueError("크기로 정하는 설정은 level이나 change 가운데 하나만 받습니다")
            return self
        if self.on is None or has_level or has_change:
            raise ValueError("켜고 끄는 설정은 on만 받습니다")
        return self


class SystemSettingChangeData(_Message):
    """
    시스템 설정을 바꾼 결과. 바꾼 뒤에 다시 읽은 값입니다.

    @param setting: 바꾼 설정
    @param level: 바꾼 뒤의 값(크기로 정하는 설정)
    @param previous_level: 바꾸기 전의 값
    @param on: 바꾼 뒤에 켜져 있는지(켜고 끄는 설정)
    @param previous_on: 바꾸기 전에 켜져 있었는지
    @param unmuted: 음량을 올리면서 음소거를 함께 풀었는지
    """

    setting: SystemSetting
    level: _Level | None = None
    previous_level: _Level | None = None
    on: bool | None = None
    previous_on: bool | None = None
    unmuted: bool = False


class PowerAction(StrEnum):
    """전원 동작(PW-01)."""

    LOCK = "lock"
    SLEEP = "sleep"
    HIBERNATE = "hibernate"
    SHUTDOWN = "shutdown"
    RESTART = "restart"


class PowerArguments(_Message):
    """
    @param action: 할 전원 동작
    """

    action: PowerAction


class PowerData(_Message):
    """
    전원 동작을 받아들인 결과.

    화면 잠금은 바로 하고, 그 밖의 동작은 답을 보내고 말을 마칠 틈을 둔 뒤에 합니다.

    @param action: 받아들인 동작
    @param delay_seconds: 이만큼 뒤에 합니다(초). 0이면 이미 했습니다.
    """

    action: PowerAction
    delay_seconds: Annotated[float, Field(ge=0)] = 0.0


# ── input.idle: 사용자가 PC를 쓰지 않은 시간 (PW-04, HST-CTL-05) ──


class InputIdleData(_Message):
    """
    @param idle_seconds: 사용자가 키보드와 마우스를 마지막으로 쓴 뒤로 흐른 시간(초)
    """

    idle_seconds: Annotated[float, Field(ge=0)]


# 한 번에 받아 적는 글과, 클립보드로 오가는 글의 가장 긴 길이(글자 수).
TEXT_TYPE_MAX_CHARACTERS = 2000
# 받아 적을 프로그램의 이름으로 받는 가장 긴 길이.
TEXT_TYPE_APP_NAME_MAX = 80
CLIPBOARD_MAX_CHARACTERS = 20000


class TextTypeArguments(_Message):
    """
    @param text: 지금 쓰는 창의 커서 자리에 적을 글
    @param app_name: 글을 받을 프로그램의 이름. 주면 그 프로그램의 창을 앞으로 가져와 적습니다. 비우면 지금 쓰는 창
    @param app_name_guessed: app_name이 사용자의 말에서 짐작한 것인지. 짐작이면 그 창이 없을 때 지금 쓰는 창에
        적고, 짐작이 아니면 그 창이 없을 때 적지 않고 실패로 알립니다.
    """

    text: Annotated[str, Field(min_length=1, max_length=TEXT_TYPE_MAX_CHARACTERS)]
    app_name: Annotated[str, Field(min_length=1, max_length=TEXT_TYPE_APP_NAME_MAX)] | None = None
    app_name_guessed: bool = False


class TextTypeData(_Message):
    """
    받아 적은 결과.

    @param typed_characters: 적은 글자 수
    @param line_breaks: 넣은 줄바꿈의 수. 보내기나 확인으로 듣는 Enter가 아니라 줄만 바꾸는 키로 넣습니다.
    @param app_name: 글을 받은 프로그램의 이름. 알 수 없으면 None
    @param window_title: 글을 받은 창의 제목. 알 수 없으면 None
    @param rect: 글을 받은 창의 자리. 알 수 없으면 None
    """

    typed_characters: Annotated[int, Field(ge=0)]
    line_breaks: Annotated[int, Field(ge=0)] = 0
    app_name: str | None = None
    window_title: str | None = None
    rect: ScreenRect | None = None


class ClipboardReadArguments(_Message):
    """
    @param max_characters: 이보다 긴 글은 앞부분만 돌려줍니다.
    """

    max_characters: Annotated[int, Field(ge=1, le=CLIPBOARD_MAX_CHARACTERS)] = 4000


class ClipboardReadData(_Message):
    """
    클립보드에서 읽은 글.

    @param text: 읽은 글. 클립보드가 비었거나 글이 아닌 것(그림, 파일)이 들어 있으면 None
    @param total_characters: 클립보드에 있는 글의 전체 글자 수
    @param is_cut: 길어서 앞부분만 돌려줬는지
    """

    text: str | None = None
    total_characters: Annotated[int, Field(ge=0)] = 0
    is_cut: bool = False


class ClipboardWriteArguments(_Message):
    """
    @param text: 클립보드에 넣을 글. 전에 있던 내용은 지워집니다.
    """

    text: Annotated[str, Field(min_length=1, max_length=CLIPBOARD_MAX_CHARACTERS)]


class ClipboardWriteData(_Message):
    """
    @param characters: 클립보드에 넣은 글자 수
    """

    characters: Annotated[int, Field(ge=0)]
