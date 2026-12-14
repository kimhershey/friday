"""
@file assembly.py
@description 상태 표시와 긴급 정지(HST-STAT) — 설정에 맞춰 트레이, 단축키, 표시 창, 상태 패널을 조립합니다.
@module agent.status.assembly
"""

from dataclasses import dataclass

from agent.control.input_exit import InputExit
from agent.screen.windows_screen_grabber import build_screen_grabber
from agent.settings import AgentSettings
from agent.status.display_director import DisplayDirector
from agent.status.display_messages import DisplayAddresses
from agent.status.display_process import build_display_windows
from agent.status.ports import HostCommand, HotkeyRegistrar, TrayIcon
from agent.status.pystray_tray import build_tray_icon
from agent.status.status_board import StatusBoard
from agent.status.status_panel import PanelLink, PanelVoice, RequestQuit, StatusPanel
from agent.status.tray_labels import tray_labels
from agent.status.windows_fullscreen import build_fullscreen_probe
from agent.status.windows_hotkeys import build_hotkey_registrar
from shared.config.settings import AgentStatusSettings, Locale
from shared.domain.display import ScreenMode


@dataclass(frozen=True)
class StatusDevices:
    """
    이 운영체제에서 쓸 수 있는 트레이와 단축키.

    @param tray: 트레이 아이콘. 쓸 수 없거나 꺼 두었으면 None
    @param hotkeys: 전역 단축키. 쓸 수 없거나 꺼 두었으면 None
    """

    tray: TrayIcon | None = None
    hotkeys: HotkeyRegistrar | None = None

    @property
    def is_available(self) -> bool:
        """트레이나 단축키 가운데 하나라도 쓸 수 있는지."""
        return self.tray is not None or self.hotkeys is not None


def build_status_devices(settings: AgentStatusSettings, locale: Locale) -> StatusDevices:
    """
    이 운영체제의 트레이와 단축키를 만듭니다.

    @param settings: 트레이와 단축키의 설정
    @param locale: 트레이의 메뉴에 쓸 표시 언어
    @returns: 쓸 수 있는 것. Windows가 아니거나 설정에서 꺼 두었으면 None으로 둡니다.
    """
    tray: TrayIcon | None = None
    if settings.tray_enabled:
        tray = build_tray_icon(tray_labels(locale))

    hotkeys: HotkeyRegistrar | None = None
    if settings.hotkeys_enabled:
        hotkeys = build_hotkey_registrar()
    return StatusDevices(tray=tray, hotkeys=hotkeys)


def build_display_director(settings: AgentSettings) -> DisplayDirector | None:
    """
    프라이데이의 창을 띄우고 감추는 쪽을 만듭니다(HST-STAT-04~06).

    @param settings: 호스트 에이전트의 설정. 표시 창, 웹 서버의 주소, 화면 토큰을 읽습니다.
    @returns: 창을 띄우는 쪽. Windows가 아니거나 설정에서 꺼 두었으면 None
    """
    display = settings.display
    if not display.enabled:
        return None
    # 모니터의 구성은 화면을 찍는 쪽이 읽습니다. 읽을 수 없으면 창을 어디에 둘지 알 수 없습니다.
    monitors = build_screen_grabber()
    if monitors is None:
        return None
    main_token = settings.screen_access.main_token
    overlay_token = settings.screen_access.overlay_token
    windows = build_display_windows(
        addresses=DisplayAddresses(
            web_base_url=settings.web_endpoint.http_base_url,
            main_token=main_token.get_secret_value() if main_token is not None else None,
            overlay_token=overlay_token.get_secret_value() if overlay_token is not None else None,
            uses_panel_windows=display.panel_windows_enabled,
        ),
        is_capture_excluded=display.capture_excluded,
        restart_seconds=display.restart_seconds,
        are_panels_on_top=display.panels_on_top,
        command=display.command,
    )
    if windows is None:
        return None
    return DisplayDirector(
        windows=windows,
        monitors=monitors,
        fullscreen=build_fullscreen_probe(),
        over_fullscreen=display.over_fullscreen,
        is_capture_excluded=display.capture_excluded,
        mark_monitor=display.mark_monitor,
        # 판 밖의 클릭을 넘기지 못하면 보조 모니터를 통째로 막게 되므로 띄우지 않습니다.
        shows_side=display.click_through_enabled,
        uses_panel_windows=display.panel_windows_enabled,
        are_panels_on_top=display.panels_on_top,
        survey_seconds=display.survey_seconds,
        hide_delay_seconds=display.hide_delay_seconds,
    )


def hotkey_keys(settings: AgentStatusSettings) -> dict[HostCommand, str]:
    """
    설정에 적은 단축키를 일마다 모읍니다.

    @param settings: 트레이와 단축키의 설정
    @returns: 일과 그 단축키. 비워 둔 것은 빈 글
    """
    return {
        HostCommand.CALL: settings.hotkey_call,
        HostCommand.TOGGLE_MUTE: settings.hotkey_mute,
        HostCommand.EMERGENCY_STOP: settings.hotkey_stop,
        HostCommand.TOGGLE_SCREEN_MODE: settings.hotkey_screen_mode,
        HostCommand.TOGGLE_PANELS: settings.hotkey_panels,
    }


def build_status_panel(
    settings: AgentStatusSettings,
    *,
    link: PanelLink,
    devices: StatusDevices,
    voice: PanelVoice | None,
    input_exit: InputExit | None,
    request_quit: RequestQuit | None = None,
    display: DisplayDirector | None = None,
) -> StatusPanel:
    """
    상태 패널을 조립합니다.

    @param settings: 트레이와 단축키의 설정
    @param link: 백엔드 연결
    @param devices: 이 운영체제의 트레이와 단축키
    @param voice: 음성 대화. 소리 장치 없이 돌면 None
    @param input_exit: 마우스와 키보드 입력의 출구
    @param request_quit: 프라이데이를 모두 끝내 달라고 작업 실행기에 청하는 함수(트레이의 "종료")
    @param display: 프라이데이의 창을 띄우고 감추는 쪽. 쓸 수 없으면 None
    @returns: 상태 패널
    """
    return StatusPanel(
        link=link,
        # 백엔드가 붙으면 지금의 화면 모드를 알려 줍니다. 그 전에는 최대화로 봅니다.
        board=StatusBoard(initial_mode=ScreenMode.MAXIMIZED),
        voice=voice,
        input_exit=input_exit,
        tray=devices.tray,
        hotkeys=devices.hotkeys,
        hotkey_keys=hotkey_keys(settings),
        refresh_seconds=settings.refresh_seconds,
        stop_block_seconds=settings.stop_block_seconds,
        request_quit=request_quit,
        display=display,
    )
