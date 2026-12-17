"""
@file __main__.py
@description 호스트 에이전트(EU-03)의 실행 진입점입니다. 저장소 루트에서 `python -m agent`로 띄웁니다.
@module agent.__main__

백엔드와의 연결을 유지하고, 백엔드가 시킨 PC 제어와 조회 명령을 수행합니다(HST-CTL).
소리 장치를 쓸 수 있으면 음성 대화(`agent.voice`)와 알람음도 함께 돌립니다. 장치와 모델을 고르는 일은
`agent.voice.assembly`가 맡습니다. 트레이와 상태 표시 창은 해당 구현 단계에서 더합니다.
"""

import asyncio
import logging
import signal
from collections.abc import Callable, Sequence
from types import FrameType

from pydantic import BaseModel

from agent.audio.alarm_player import AlarmPlayer
from agent.control.app_manager import AppManager
from agent.control.command_executor import CommandExecutor
from agent.control.document_renderer import LocalDocumentRenderer
from agent.control.input_actions import InputActions
from agent.control.input_exit import InputExit
from agent.control.input_idle import InputIdle
from agent.control.local_file_manager import LocalFileManager
from agent.control.media_control import MediaControl
from agent.control.ports import (
    AppController,
    DocumentRenderer,
    FileManager,
    IdleProbe,
    InputDevice,
    MediaController,
    PowerController,
    SettingsController,
    ShellRunner,
    TextController,
)
from agent.control.power_control import PowerControl
from agent.control.psutil_system_probe import PsutilSystemProbe
from agent.control.startup_control import StartupControl, build_startup_control
from agent.control.subprocess_shell_runner import SubprocessShellRunner
from agent.control.system_settings import SystemSettings
from agent.control.text_entry import TextEntry
from agent.control.windows_app_controller import build_app_controller
from agent.control.windows_input_device import build_input_device
from agent.control.windows_input_idle import build_idle_probe
from agent.control.windows_media_keys import build_media_controller
from agent.control.windows_power_controller import build_power_controller
from agent.control.windows_settings_controller import build_settings_controller
from agent.control.windows_text_controller import build_text_controller
from agent.link.backend_link import BackendLink
from agent.link.quit_control import QuitControl
from agent.link.scheduler_link import SchedulerLink
from agent.link.websocket_connector import WebSocketConnector
from agent.screen.own_windows import OwnWindows
from agent.screen.ports import ElementReader, ScreenGrabber, TextReader
from agent.screen.screen_capture import ScreenCapture
from agent.screen.windows_element_reader import build_element_reader
from agent.screen.windows_screen_grabber import build_screen_grabber
from agent.screen.windows_text_reader import build_text_reader
from agent.settings import AgentSettings, load_agent_settings
from agent.status.assembly import (
    StatusDevices,
    build_display_director,
    build_status_devices,
    build_status_panel,
)
from agent.status.display_director import DisplayDirector
from agent.status.display_options_control import DisplayOptionsControl
from agent.status.hotkey_control import HotkeyControl
from agent.voice.assembly import Voice, build_voice
from agent.voice.listening_control import ListeningControl
from shared.config.settings import AgentStatusSettings, Locale
from shared.logging.setup import configure_logging
from shared.protocol.alarm_link import RingingAlarm
from shared.protocol.host_audio import (
    COMMAND_AUDIO_SELECT,
    COMMAND_AUDIO_STATUS,
    COMMAND_AUDIO_TEST_TONE,
    COMMAND_VOICE_SET_MUTED,
    AudioSelectArguments,
    VoiceMuteArguments,
)
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_APPS_CLOSE,
    COMMAND_APPS_FOCUS,
    COMMAND_APPS_LAUNCH,
    COMMAND_APPS_LIST,
    COMMAND_APPS_RUNNING,
    COMMAND_CLIPBOARD_READ,
    COMMAND_CLIPBOARD_WRITE,
    COMMAND_FILES_COPY,
    COMMAND_FILES_CREATE,
    COMMAND_FILES_DELETE,
    COMMAND_FILES_INSPECT,
    COMMAND_FILES_MOVE,
    COMMAND_FILES_OPEN,
    COMMAND_FILES_SEARCH,
    COMMAND_INPUT_IDLE,
    COMMAND_MEDIA_CONTROL,
    COMMAND_POWER_RUN,
    COMMAND_SETTINGS_GET,
    COMMAND_SETTINGS_SET,
    COMMAND_SHELL_RUN,
    COMMAND_SYSTEM_STATUS,
    COMMAND_TEXT_TYPE,
    COMMAND_WINDOWS_ARRANGE,
    AppCloseArguments,
    AppListArguments,
    AppNameArguments,
    ClipboardReadArguments,
    ClipboardWriteArguments,
    FileChangeData,
    FileCreateArguments,
    FileDeleteArguments,
    FileInspectData,
    FilePathArguments,
    FileSearchArguments,
    FileTransferArguments,
    MediaControlArguments,
    NoArguments,
    PowerArguments,
    ShellRunArguments,
    SystemSettingArguments,
    SystemStatusArguments,
    SystemStatusData,
    TextTypeArguments,
    WindowArrangeArguments,
)
from shared.protocol.host_display import (
    COMMAND_DISPLAY_OPTIONS_SET,
    COMMAND_DISPLAY_OPTIONS_STATUS,
    DisplayOptionsSetArguments,
)
from shared.protocol.host_document import COMMAND_DOCUMENT_RENDER, DocumentRenderArguments
from shared.protocol.host_hotkeys import (
    COMMAND_HOTKEYS_SET,
    COMMAND_HOTKEYS_STATUS,
    HotkeysSetArguments,
)
from shared.protocol.host_input import COMMAND_INPUT_ACT, InputActArguments
from shared.protocol.host_link import CAPABILITY_DISPLAY, CAPABILITY_STATUS
from shared.protocol.host_listening import (
    COMMAND_LISTENING_SET,
    COMMAND_LISTENING_STATUS,
    ListeningSetArguments,
)
from shared.protocol.host_quit import COMMAND_FRIDAY_QUIT
from shared.protocol.host_screen import COMMAND_SCREEN_CAPTURE, ScreenCaptureArguments
from shared.protocol.host_startup import (
    COMMAND_STARTUP_SET,
    COMMAND_STARTUP_STATUS,
    StartupSetArguments,
)

logger = logging.getLogger(__name__)


def _install_stop_signals(stop_event: asyncio.Event) -> None:
    """끝내라는 신호를 받으면 연결을 닫고 끝나게 합니다. Windows에서도 같은 방식으로 겁니다."""
    loop = asyncio.get_running_loop()

    def _request_stop(_signal_number: int, _frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(stop_event.set)

    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    sigbreak = getattr(signal, "SIGBREAK", None)
    if sigbreak is not None:
        signal.signal(sigbreak, _request_stop)


def build_command_executor(
    backend_link: BackendLink,
    *,
    files: FileManager | None = None,
    documents: DocumentRenderer | None = None,
    shell: ShellRunner | None = None,
    apps: AppController | None = None,
    media: MediaController | None = None,
    settings: SettingsController | None = None,
    power: PowerController | None = None,
    power_grace_seconds: float = 0.0,
    startup: StartupControl | None = None,
    idle: IdleProbe | None = None,
    text: TextController | None = None,
    pointer: InputDevice | None = None,
    grabber: ScreenGrabber | None = None,
    elements: ElementReader | None = None,
    texts: TextReader | None = None,
    own_window_titles: Sequence[str] = (),
    input_exit: InputExit | None = None,
) -> CommandExecutor:
    """
    명령 실행기를 만들어 명령마다 처리기를 등록하고, 백엔드 연결에 겁니다.

    @param backend_link: 백엔드 연결
    @param files: 파일과 폴더를 다루는 구현. 비우면 이 PC의 파일 시스템을 다룹니다.
    @param documents: 그림 파일과 PDF를 한 쪽씩 꺼내는 구현. 비우면 이 PC의 파일을 읽습니다.
    @param shell: 셸 명령을 돌리는 구현. 비우면 이 PC의 셸로 돌립니다.
    @param apps: 프로그램과 창을 다루는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 프로그램 명령을 받지 않습니다.
    @param media: 미디어 키를 누르는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 미디어 명령을 받지 않습니다.
    @param settings: 시스템 설정을 다루는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 설정 명령을 받지 않습니다.
    @param power: 전원 동작을 하는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 전원 명령을 받지 않습니다.
    @param power_grace_seconds: 절전, 종료 같은 동작을 받아들인 뒤 실제로 하기까지 두는 틈(초)
    @param startup: 자동 시작과 깨우기 타이머를 보고 바꾸는 처리기. 비우면 이 운영체제의 것을 쓰고, 없으면 그 명령을 받지 않습니다.
    @param idle: 사용자가 PC를 쓰지 않은 시간을 재는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 그 명령을 받지 않습니다.
    @param text: 글을 적고 클립보드를 다루는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 그 명령을 받지 않습니다.
    @param pointer: 마우스와 키 입력을 넣는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 화면 조작의 입력 명령을 받지 않습니다.
    @param grabber: 화면을 찍는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 화면을 찍으라는 명령을 받지 않습니다.
    @param elements: 화면 요소를 읽는 구현. 비우면 이 운영체제의 것을 쓰고, 없으면 그림만 돌려줍니다.
    @param texts: 그림에서 글자를 읽는 구현. 비우면 이 운영체제의 것을 씁니다(화면 요소가 적은 창에서만 읽음).
    @param own_window_titles: 프라이데이가 띄운 창의 제목. 화면을 찍을 때 이 창은 뺍니다.
    @param input_exit: 마우스와 키보드 입력의 출구. 긴급 정지와 함께 쓰려면 넘기고, 비우면 여기서 만듭니다.
    @returns: 명령 실행기
    """
    system_probe = PsutilSystemProbe()

    async def read_system_status(arguments: SystemStatusArguments) -> SystemStatusData:
        return await system_probe.read_status(arguments.process_limit)

    async def send_result(kind: str, payload: BaseModel, reply_to: str) -> None:
        await backend_link.send(kind, payload, reply_to=reply_to)

    files = files or LocalFileManager()
    documents = documents or LocalDocumentRenderer()
    shell = shell or SubprocessShellRunner()

    async def inspect_path(arguments: FilePathArguments) -> FileInspectData:
        return await files.inspect(arguments.path)

    async def open_path(arguments: FilePathArguments) -> FileChangeData:
        return await files.open(arguments.path)

    executor = CommandExecutor(send_result)
    executor.register(COMMAND_SYSTEM_STATUS, SystemStatusArguments, read_system_status)
    executor.register(COMMAND_FILES_SEARCH, FileSearchArguments, files.search)
    executor.register(COMMAND_FILES_INSPECT, FilePathArguments, inspect_path)
    executor.register(COMMAND_FILES_OPEN, FilePathArguments, open_path)
    executor.register(COMMAND_FILES_CREATE, FileCreateArguments, files.create)
    executor.register(COMMAND_FILES_MOVE, FileTransferArguments, files.move)
    executor.register(COMMAND_FILES_COPY, FileTransferArguments, files.copy)
    executor.register(COMMAND_FILES_DELETE, FileDeleteArguments, files.delete)
    executor.register(COMMAND_DOCUMENT_RENDER, DocumentRenderArguments, documents.render)
    executor.register(COMMAND_SHELL_RUN, ShellRunArguments, shell.run)

    # 프로그램과 창은 운영체제마다 구현이 달라, 구현이 있는 곳에서만 명령을 받습니다.
    app_controller = apps or build_app_controller()
    if app_controller is not None:
        app_manager = AppManager(app_controller)
        executor.register(COMMAND_APPS_LIST, AppListArguments, app_manager.list_installed)
        executor.register(COMMAND_APPS_RUNNING, NoArguments, app_manager.running)
        executor.register(COMMAND_APPS_LAUNCH, AppNameArguments, app_manager.launch)
        executor.register(COMMAND_APPS_FOCUS, AppNameArguments, app_manager.focus)
        executor.register(COMMAND_APPS_CLOSE, AppCloseArguments, app_manager.close)
        executor.register(COMMAND_WINDOWS_ARRANGE, WindowArrangeArguments, app_manager.arrange)
    media_controller = media or build_media_controller()
    if media_controller is not None:
        media_control = MediaControl(media_controller)
        executor.register(COMMAND_MEDIA_CONTROL, MediaControlArguments, media_control.control)
    settings_controller = settings or build_settings_controller()
    if settings_controller is not None:
        system_settings = SystemSettings(settings_controller)
        executor.register(COMMAND_SETTINGS_GET, NoArguments, system_settings.get)
        executor.register(COMMAND_SETTINGS_SET, SystemSettingArguments, system_settings.change)
    power_controller = power or build_power_controller()
    if power_controller is not None:
        power_control = PowerControl(power_controller, grace_seconds=power_grace_seconds)
        executor.register(COMMAND_POWER_RUN, PowerArguments, power_control.run)
    startup_control = startup or build_startup_control()
    if startup_control is not None:
        executor.register(COMMAND_STARTUP_STATUS, NoArguments, startup_control.status)
        executor.register(COMMAND_STARTUP_SET, StartupSetArguments, startup_control.change)
    idle_probe = idle or build_idle_probe()
    if idle_probe is not None:
        executor.register(COMMAND_INPUT_IDLE, NoArguments, InputIdle(idle_probe).read)
    # 마우스, 키, 글 입력은 모두 이 출구 하나로만 나갑니다(PRE-01).
    text_controller = text or build_text_controller()
    input_device = pointer or build_input_device()
    input_exit = input_exit or InputExit(device=input_device, typist=text_controller)
    if text_controller is not None:
        text_entry = TextEntry(text_controller, apps=app_controller, exit_=input_exit)
        executor.register(COMMAND_TEXT_TYPE, TextTypeArguments, text_entry.type)
        executor.register(COMMAND_CLIPBOARD_READ, ClipboardReadArguments, text_entry.read_clipboard)
        executor.register(
            COMMAND_CLIPBOARD_WRITE, ClipboardWriteArguments, text_entry.write_clipboard
        )
    # 화면을 찍으려면 창을 알아보는 구현도 있어야 합니다(지금 쓰는 창을 고름).
    screen_grabber = grabber or build_screen_grabber()
    own_windows = OwnWindows(titles=own_window_titles)
    if screen_grabber is not None and app_controller is not None:
        screen_capture = ScreenCapture(
            screen_grabber,
            app_controller,
            own=own_windows,
            elements=elements or build_element_reader(),
            texts=texts or build_text_reader(),
        )
        executor.register(COMMAND_SCREEN_CAPTURE, ScreenCaptureArguments, screen_capture.capture)
    # 화면 조작의 입력은 누를 자리의 창을 알아볼 수 있을 때만 받습니다.
    if input_device is not None and screen_grabber is not None and app_controller is not None:
        input_actions = InputActions(
            input_exit, grabber=screen_grabber, apps=app_controller, own=own_windows
        )
        executor.register(COMMAND_INPUT_ACT, InputActArguments, input_actions.act)
    executor.attach(backend_link.router)
    return executor


def _log_alarms(alarms: Sequence[RingingAlarm]) -> None:
    """스피커가 없을 때: 울려야 하는 알람이 몇 건인지만 남깁니다."""
    if alarms:
        logger.warning("소리 장치가 없어 알람 %d건의 알람음을 내지 못합니다", len(alarms))


def _register_audio_commands(executor: CommandExecutor, voice: Voice) -> None:
    """소리 장치를 보고 바꾸는 명령과 듣기를 끄고 켜는 명령을 등록합니다. 음성 대화가 있을 때만 받습니다(HST-AUD)."""
    control = voice.device_control
    executor.register(COMMAND_AUDIO_STATUS, NoArguments, control.status)
    executor.register(COMMAND_AUDIO_SELECT, AudioSelectArguments, control.select)
    executor.register(COMMAND_AUDIO_TEST_TONE, NoArguments, control.test_tone)
    # 말이나 글로 시킨 음소거(VO-08). 트레이와 단축키의 음소거와 같은 일을 합니다.
    listening = ListeningControl(voice.session)
    executor.register(COMMAND_VOICE_SET_MUTED, VoiceMuteArguments, listening.set_muted)
    # 설정 창에서 호출어 감도와 이어서 듣는 시간을 보고 바꾸는 명령(UI-06).
    settings_control = voice.listening_settings
    executor.register(COMMAND_LISTENING_STATUS, NoArguments, settings_control.status)
    executor.register(COMMAND_LISTENING_SET, ListeningSetArguments, settings_control.change)


async def run(
    settings: AgentSettings,
    *,
    build: Callable[[AgentSettings, BackendLink], Voice | None] = build_voice,
    build_status: Callable[[AgentStatusSettings, Locale], StatusDevices] = build_status_devices,
    build_display: Callable[[AgentSettings], DisplayDirector | None] = build_display_director,
) -> None:
    """
    호스트 에이전트를 돌립니다.

    @param settings: 검증된 호스트 에이전트 설정
    @param build: 음성 대화를 조립하는 함수. 소리 장치를 쓸 수 없으면 None을 돌려주고,
        그때는 알람의 목록만 받고 소리는 내지 않습니다.
    @param build_status: 트레이와 전역 단축키를 만드는 함수.
    @param build_display: 프라이데이의 창을 띄우고 감추는 쪽을 만드는 함수. 트레이, 단축키, 창 가운데
        쓸 수 있는 것이 하나도 없으면 상태 패널을 띄우지 않습니다.
    """
    link_settings = settings.backend_link
    # 트레이, 단축키, 표시 창이 있으면 음성 상태와 화면 모드를 주고받겠다고 알립니다(HST-STAT).
    status_devices = build_status(settings.status, settings.app.locale)
    display = build_display(settings)
    has_status_panel = status_devices.is_available or display is not None
    capabilities = [CAPABILITY_CONTROL]
    if has_status_panel:
        capabilities += [CAPABILITY_STATUS, CAPABILITY_DISPLAY]
    backend_link = BackendLink(
        connector=WebSocketConnector(),
        ws_base_url=settings.backend_endpoint.ws_base_url,
        service_token=link_settings.token.get_secret_value(),
        heartbeat_seconds=link_settings.heartbeat_seconds,
        reconnect_min_seconds=link_settings.reconnect_min_seconds,
        reconnect_max_seconds=link_settings.reconnect_max_seconds,
        capabilities=capabilities,
    )
    # 마우스, 키, 글 입력의 출구는 하나뿐이고, 긴급 정지가 이 출구를 막습니다(PRE-01, HST-STAT-03).
    text_controller = build_text_controller()
    input_device = build_input_device()
    input_exit = InputExit(device=input_device, typist=text_controller)
    executor = build_command_executor(
        backend_link,
        power_grace_seconds=settings.power.grace_seconds,
        own_window_titles=settings.screen.own_window_titles,
        text=text_controller,
        pointer=input_device,
        input_exit=input_exit,
    )

    # 음성 대화: 소리 장치와 모델이 있으면 듣고 말합니다(HST-WAKE, HST-AUD).
    parts = [backend_link.run]
    voice = build(settings, backend_link)
    if voice is not None:
        voice.session.register_handlers(backend_link.router)
        _register_audio_commands(executor, voice)
        voice.wake_word.warm_up()
        parts.append(voice.session.run)

    # 알람: 작업 실행기가 알려 주는 목록대로 알람음을 냅니다(IF-08, SC-02).
    on_alarms = _log_alarms
    if voice is not None:
        alarm_player = AlarmPlayer(speaker=voice.alarm_speaker, settings=settings.alarm)
        on_alarms = alarm_player.set_alarms
        parts.append(alarm_player.run)
    scheduler_link = SchedulerLink(
        connector=WebSocketConnector(), settings=settings.scheduler_link, on_alarms=on_alarms
    )
    parts.append(scheduler_link.run)
    # 말이나 글로 한 "프라이데이 종료". 트레이의 "종료"와 같이 작업 실행기에 청합니다.
    quit_control = QuitControl(
        scheduler_link.request_quit, is_connected=lambda: scheduler_link.is_connected
    )
    executor.register(COMMAND_FRIDAY_QUIT, NoArguments, quit_control.quit)

    # 상태 표시와 긴급 정지: 트레이와 단축키로 음소거, 정지, 화면 모드, 종료를 다루고 창을 띄웁니다(HST-STAT).
    if has_status_panel:
        panel = build_status_panel(
            settings.status,
            link=backend_link,
            devices=status_devices,
            voice=voice.session if voice is not None else None,
            input_exit=input_exit,
            request_quit=scheduler_link.request_quit,
            display=display,
        )
        panel.register_handlers(backend_link.router)
        parts.append(panel.run)
        # 설정 창에서 단축키를 보고 바꾸는 명령(UI-19). 단축키를 쓸 수 있을 때만 받습니다.
        if panel.has_hotkeys:
            hotkey_control = HotkeyControl(panel)
            executor.register(COMMAND_HOTKEYS_STATUS, NoArguments, hotkey_control.status)
            executor.register(COMMAND_HOTKEYS_SET, HotkeysSetArguments, hotkey_control.change)
        # 설정 창에서 표시 창의 설정을 보고 바꾸는 명령(UI-12). 창을 띄울 수 있을 때만 받습니다.
        if display is not None:
            options_control = DisplayOptionsControl(display)
            executor.register(COMMAND_DISPLAY_OPTIONS_STATUS, NoArguments, options_control.status)
            executor.register(
                COMMAND_DISPLAY_OPTIONS_SET, DisplayOptionsSetArguments, options_control.change
            )

    stop_event = asyncio.Event()
    _install_stop_signals(stop_event)
    logger.info("호스트 에이전트 시작")
    try:
        await asyncio.gather(*(part(stop_event) for part in parts))
    finally:
        await executor.aclose()
        if voice is not None:
            voice.close()
        logger.info("호스트 에이전트 종료")


def main() -> None:
    """설정을 읽고 호스트 에이전트를 띄웁니다."""
    settings = load_agent_settings()
    settings.register_secrets()
    configure_logging("agent", settings.logging)
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
