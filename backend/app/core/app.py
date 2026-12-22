"""
@file app.py
@description 기반(SVC-CORE-01) — 백엔드 앱을 조립합니다. 설정, 저장소, 서비스, router를 잇습니다.
@module backend.app.core.app
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.adapters.database_trace_sink import DatabaseTraceSink
from backend.app.adapters.guarded_http_proxy import GuardedHttpProxy
from backend.app.adapters.http_speech_engines import HttpSpeechRecognizer, HttpSpeechSynthesizer
from backend.app.adapters.http_speech_server_probe import HttpSpeechServerProbe
from backend.app.adapters.installed_chrome_locator import InstalledChromeLocator
from backend.app.adapters.llama_cpp_engines import LlamaCppEngineProvider
from backend.app.adapters.mcp_sdk_connector import SdkMcpConnector
from backend.app.adapters.open_meteo_weather import OpenMeteoWeather
from backend.app.adapters.playwright_operated_browser import PlaywrightOperatedBrowser
from backend.app.adapters.playwright_web_browser import PlaywrightWebBrowser
from backend.app.adapters.tcp_internet_probe import TcpInternetProbe
from backend.app.core.errors import install_error_handlers
from backend.app.core.settings import BackendSettings
from backend.app.ports.chat_engines import ChatEngineProvider
from backend.app.ports.internet_probe import InternetProbe
from backend.app.ports.mcp import McpConnector
from backend.app.ports.setup_probes import ChromeLocator, SpeechServerKind, SpeechServerProbe
from backend.app.ports.speech_engines import SpeechRecognizer, SpeechSynthesizer
from backend.app.ports.weather import WeatherSource
from backend.app.ports.web_browser import OperatedBrowser, SearchWindow, WebBrowser
from backend.app.repositories.health_repository import HealthRepository
from backend.app.routers import (
    activities,
    alarms,
    approvals,
    audio_devices,
    backups,
    browser_window,
    conversations,
    dataset_exports,
    display,
    display_options,
    feedback,
    health,
    host_link,
    hotkey_settings,
    jobs,
    listening_settings,
    mcp_servers,
    memories,
    model_uploads,
    models,
    permission_settings,
    procedures,
    quiet_hours,
    schedules,
    setup,
    startup,
    system,
    tools,
    training_samples,
    ui_settings,
    user_profile,
    voice_output,
    voice_session,
    voice_status,
    window_positions,
    yield_settings,
)
from backend.app.services import alarm_phrases, job_phrases, voice_phrases
from backend.app.services.activity_service import ActivityService
from backend.app.services.alarm_service import AlarmService
from backend.app.services.approval_service import ApprovalService
from backend.app.services.audio_device_service import AudioDeviceService
from backend.app.services.backup_service import BackupService
from backend.app.services.briefing_service import (
    BriefingService,
    ScheduleTodayReader,
    SettingsBriefingStore,
)
from backend.app.services.browser_window_service import BrowserWindowService
from backend.app.services.collected_record_service import CollectedRecordService
from backend.app.services.connectivity_service import ConnectivityService
from backend.app.services.conversation_search_service import ConversationSearchService
from backend.app.services.conversation_service import ConversationService
from backend.app.services.dataset_export_service import DatasetExportService
from backend.app.services.display_options_service import DisplayOptionsService
from backend.app.services.display_service import DisplayService
from backend.app.services.document_service import DocumentService
from backend.app.services.export_preview_service import ExportPreviewService
from backend.app.services.feedback_service import FeedbackService
from backend.app.services.health_service import HealthService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.host_status_service import HostStatusService
from backend.app.services.hotkey_settings_service import HotkeySettingsService
from backend.app.services.input_record_service import InputRecordService
from backend.app.services.job_report_service import JobReportService
from backend.app.services.job_service import JobService, UnfinishedJobReader
from backend.app.services.listening_settings_service import ListeningSettingsService
from backend.app.services.mcp_connection_service import McpConnectionService
from backend.app.services.mcp_server_service import McpServerService
from backend.app.services.memory_service import MemoryService
from backend.app.services.model_eval_service import ModelEvalService
from backend.app.services.model_service import ModelService
from backend.app.services.model_upload_service import ModelUploadService
from backend.app.services.notice_voice_service import NoticeVoiceService
from backend.app.services.operating_mark_service import OperatingMarkService
from backend.app.services.operating_mode_reader import build_operating_mode_reader
from backend.app.services.permission_settings_service import PermissionSettingsService
from backend.app.services.power_off_service import PowerOffService
from backend.app.services.procedure_service import ProcedureService
from backend.app.services.quiet_hours_service import QuietHoursService
from backend.app.services.sample_service import SampleService
from backend.app.services.schedule_command_service import ScheduleCommandService
from backend.app.services.schedule_notice_service import ScheduleNoticeService
from backend.app.services.schedule_service import ScheduleService
from backend.app.services.screen_operation_service import ScreenOperationService
from backend.app.services.screen_service import ScreenService
from backend.app.services.setup_service import SetupService, SpeechModelNames
from backend.app.services.slot_runtime_service import SlotRuntimeService
from backend.app.services.slot_service import SlotService
from backend.app.services.speech_service import SpeechService
from backend.app.services.spoken_answer_service import SpokenAnswerService
from backend.app.services.startup_service import StartupService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.system_overview_service import SystemOverviewService
from backend.app.services.tool_gateway_service import ToolGatewayService
from backend.app.services.tool_registry import ToolRegistry
from backend.app.services.typed_answer_voice_service import TypedAnswerVoiceService
from backend.app.services.ui_settings_service import UiSettingsService
from backend.app.services.unattended_turn_service import UnattendedTurnService
from backend.app.services.unheard_report_service import UnheardReportService
from backend.app.services.user_profile_service import UserProfileService
from backend.app.services.voice_output_service import VoiceOutputService
from backend.app.services.voice_session_service import VoiceSessionService
from backend.app.services.voice_turn_service import VoiceTurnService
from backend.app.services.web_address_guard import WebAddressGuard
from backend.app.services.web_operation_service import WebOperationService
from backend.app.services.web_service import WebService
from backend.app.services.window_position_service import WindowPositionService
from backend.app.services.yield_settings_service import YieldSettingsService
from backend.app.tools.briefing_tools import create_briefing_tools
from backend.app.tools.builtin import (
    create_builtin_tools,
    create_document_tools,
    create_screen_tools,
)
from shared.config.settings import Environment
from shared.db.engine import create_engine, create_session_factory
from shared.domain.display import ScreenMode
from shared.domain.jobs import JobKind
from shared.logging.event_loop import quiet_closed_connections
from shared.ports.data_storage import DataStorage
from shared.protocol.speech_link import SpeechEngineState
from shared.storage.local_file_storage import LocalFileStorage


def create_app(
    settings: BackendSettings,
    *,
    engine: AsyncEngine | None = None,
    chat_engines: ChatEngineProvider | None = None,
    storage: DataStorage | None = None,
    recognizer: SpeechRecognizer | None = None,
    synthesizer: SpeechSynthesizer | None = None,
    browser: WebBrowser | None = None,
    operated_browser: OperatedBrowser | None = None,
    internet_probe: InternetProbe | None = None,
    mcp_connector: McpConnector | None = None,
    speech_probe: SpeechServerProbe | None = None,
    weather: WeatherSource | None = None,
    chrome_locator: ChromeLocator | None = None,
) -> FastAPI:
    """
    백엔드 앱을 만듭니다.

    @param settings: 검증된 백엔드 설정
    @param engine: 이미 만든 DB 엔진. 테스트에서 넣고, 비우면 설정으로 만듭니다.
    @param chat_engines: 자리별 추론 엔진을 내주는 어댑터. 테스트에서 넣고, 비우면 llama.cpp 서버를 씁니다.
    @param storage: Data Storage 어댑터. 테스트에서 넣고, 비우면 설정의 루트로 로컬 파일 저장소를 씁니다.
    @param recognizer: 음성 인식 어댑터. 테스트에서 넣고, 비우면 음성 인식 서버를 씁니다.
    @param synthesizer: 음성 합성 어댑터. 테스트에서 넣고, 비우면 음성 합성 서버를 씁니다.
    @param browser: 웹 페이지를 여는 브라우저 어댑터. 테스트에서 넣고, 비우면 설치된 Chrome을 씁니다.
    @param operated_browser: Chrome 창을 조작하는 어댑터. 테스트에서 넣고, 비우면 설치된 Chrome을 씁니다.
    @param internet_probe: 인터넷에 닿는지 알아보는 탐침. 테스트에서 넣고, 비우면 검색 주소에 접속해 봅니다.
    @param mcp_connector: MCP 서버를 띄워 붙는 어댑터. 테스트에서 넣고, 비우면 공식 SDK로 프로세스를 띄웁니다.
    @param speech_probe: 음성 서버의 상태를 묻는 어댑터. 테스트에서 넣고, 비우면 음성 서버의 상태 확인 경로에 묻습니다.
    @param chrome_locator: Chrome이 있는지 알아보는 어댑터. 테스트에서 넣고, 비우면 이 PC에서 찾습니다.
    @returns: FastAPI 앱
    """
    owns_engine = engine is None
    database_engine = engine if engine is not None else create_engine(settings.database)
    engine_provider = (
        chat_engines if chat_engines is not None else LlamaCppEngineProvider(settings.engine_link)
    )

    speech_recognizer = (
        recognizer if recognizer is not None else HttpSpeechRecognizer(settings.speech_link)
    )
    speech_synthesizer = (
        synthesizer if synthesizer is not None else HttpSpeechSynthesizer(settings.speech_link)
    )

    web_guard = WebAddressGuard(allowed_internal_hosts=settings.browser.allowed_internal_hosts)
    # Chrome의 모든 접속은 이 프록시를 지납니다. 읽는 쪽과 조작하는 쪽이 함께 씁니다.
    web_proxy = GuardedHttpProxy(
        web_guard, connect_timeout_seconds=settings.browser.navigation_timeout_seconds
    )
    web_browser = (
        browser if browser is not None else PlaywrightWebBrowser(settings.browser, web_proxy)
    )
    web_operator = operated_browser
    # 검색 결과 페이지를 여는 보이는 창. 조작하는 창과 같은 Chrome이고, 테스트에서 넣은 가짜에는 없습니다.
    search_window: SearchWindow | None = None
    if web_operator is None:
        playwright_operator = PlaywrightOperatedBrowser(
            settings.browser, web_proxy, settings.browser.resolved_profile_dir
        )
        web_operator = playwright_operator
        search_window = playwright_operator

    if internet_probe is None:
        internet_probe = TcpInternetProbe(
            url=settings.browser.search_url_template,
            timeout_seconds=settings.browser.connectivity_timeout_seconds,
        )
    connectivity_service = ConnectivityService(
        probe=internet_probe, check_seconds=settings.browser.connectivity_check_seconds
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # 상대가 먼저 끊은 연결의 정리 오류(Windows)가 역추적으로 로그에 쌓이지 않게 합니다.
        quiet_closed_connections(asyncio.get_running_loop())
        # 앞선 실행에서 대답을 기다리다 남은 승인 요청은 취소로 닫습니다.
        await approval_service.close_stale()
        # 설정 창에서 바꾼 권한 설정(기다리는 시간, 열어도 되는 내부 주소)을 입힙니다.
        await permission_settings_service.load()
        # 설정 창에서 정한 조용한 시간을 읽어 듭니다.
        await quiet_hours_service.load()
        # 설정 창이나 말로 정한 말하는 속도와 음량을 읽어 듭니다.
        await voice_output_service.load()
        # 설정 창에서 고른 보조 모니터에 띄울 것을 읽어 듭니다.
        await display_service.load()
        # 저장된 절차의 이름을 읽어, 모델이 이름만 듣고도 알아보게 도구 설명에 싣습니다.
        await procedure_service.load()
        notice_voice_service.start()
        # 검토를 마친 MCP 도구를 도구 등록부에 올립니다. 서버는 처음 부를 때 띄웁니다.
        await mcp_server_service.load()
        # 앞선 실행에서 수행하다 남은 명령 예약은 실패로 닫습니다. 반쯤 한 일을 되풀이하지 않습니다.
        await schedule_command_service.close_stale()
        # 울리는 알람과 알림, 놓친 예약, 시각이 된 명령 예약을 살피기 시작합니다.
        schedule_notice_service.start()
        briefing_service.start()
        schedule_command_service.start()
        # 보관 기한이 지난 입력 기록을 간격마다 치웁니다.
        input_record_service.start()
        # 첫 설정을 마친 뒤에는 고른 모드(기본은 최소화·음성)로 시작합니다(UI-13).
        boot_mode = await startup_service.read_boot_mode()
        if boot_mode is not None:
            await display_service.set_mode(boot_mode)
        yield
        await notice_voice_service.aclose()
        await input_record_service.aclose()
        await audio_device_service.aclose()
        await hotkey_settings_service.aclose()
        await listening_settings_service.aclose()
        await display_options_service.aclose()
        await host_status_service.aclose()
        await schedule_command_service.aclose()
        await briefing_service.aclose()
        await weather_source.aclose()
        await schedule_notice_service.aclose()
        # 하던 음성 턴을 그만두게 하고, 거기까지의 기록이 끝나기를 기다립니다.
        await voice_turn_service.aclose()
        # 대답을 기다리던 승인 요청은 취소로 닫습니다. 기다리던 턴은 수행하지 않고 끝납니다.
        await approval_service.aclose()
        await operating_mark_service.aclose()
        # 띄워 둔 MCP 서버 프로세스를 내립니다.
        await mcp_connection_service.aclose()
        # 돌고 있는 요약 작업이 엔진을 쓰고 있을 수 있으므로 먼저 기다립니다.
        await conversation_service.drain()
        await engine_provider.aclose()
        await speech_recognizer.aclose()
        await speech_synthesizer.aclose()
        await speech_server_probe.aclose()
        await connectivity_service.aclose()
        await web_browser.aclose()
        await web_operator.aclose()
        await web_proxy.aclose()
        # 앱이 만든 엔진만 앱이 닫습니다.
        if owns_engine:
            await database_engine.dispose()

    # API 문서는 개발 환경에서만 엽니다.
    is_development = settings.app.env is Environment.DEVELOPMENT
    app = FastAPI(
        title="FRIDAY Backend",
        version="0.1.4",
        lifespan=lifespan,
        docs_url="/docs" if is_development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if is_development else None,
    )

    # 저장소와 서비스를 만들어 앱에 싣습니다. router는 여기서 꺼내 씁니다.
    session_factory = create_session_factory(database_engine)
    host_connection_service = HostConnectionService(
        heartbeat_seconds=settings.agent_link.heartbeat_seconds,
    )
    # 음성 상태와 화면 모드는 호스트 에이전트의 메시지를 받아 상태 전달 서비스로 화면에 알립니다.
    status_stream_service = StatusStreamService()
    voice_session_service = VoiceSessionService(
        host=host_connection_service, stream=status_stream_service
    )
    # 트레이가 없으면 최소화한 화면을 다시 열 길이 없으므로 최대화로 시작합니다.
    # 트레이를 다루는 호스트 에이전트에는 붙을 때 지금의 모드를 알려 줍니다(HostStatusService).
    display_service = DisplayService(
        host=host_connection_service,
        stream=status_stream_service,
        initial_mode=ScreenMode.MAXIMIZED,
        session_factory=session_factory,
    )
    # 호스트 에이전트의 트레이가 화면과 같은 상태를 보이도록 음성 상태와 화면 모드를 알립니다.
    host_status_service = HostStatusService(
        host=host_connection_service, voice=voice_session_service, display=display_service
    )
    health_service = HealthService(
        health_repository=HealthRepository(database_engine),
        host_connection_service=host_connection_service,
        connectivity_service=connectivity_service,
    )
    memory_service = MemoryService(session_factory=session_factory)
    feedback_service = FeedbackService(
        session_factory=session_factory,
        collection_default=settings.feedback.collection_default,
    )
    sample_service = SampleService(session_factory=session_factory, feedback=feedback_service)
    export_preview_service = ExportPreviewService(session_factory=session_factory)
    ui_settings_service = UiSettingsService(
        session_factory=session_factory,
        stream=status_stream_service,
        default_locale=settings.app.locale,
    )
    # 프라이데이가 사용자를 부르는 이름. 대화의 상황 정보에 붙입니다.
    user_profile_service = UserProfileService(session_factory=session_factory)
    window_position_service = WindowPositionService(session_factory=session_factory)
    # 도구: 모델이 요청한 호출은 게이트웨이가 검증, 등급 판정, 승인, 실행, 기록의 순서로 처리합니다.
    approval_service = ApprovalService(
        session_factory=session_factory,
        stream=status_stream_service,
        wait_seconds=settings.tools.approval_wait_seconds,
        voice=voice_session_service,
    )
    # 설정 창의 권한 탭이 바꾸는 값. 뜰 때 저장된 값을 읽어 승인 서비스와 웹 주소 문지기에 입힙니다.
    permission_settings_service = PermissionSettingsService(
        session_factory=session_factory,
        approvals=approval_service,
        guard=web_guard,
        default_wait_seconds=settings.tools.approval_wait_seconds,
    )
    activity_service = ActivityService(session_factory=session_factory)
    web_service = WebService(
        browser=web_browser,
        guard=web_guard,
        settings=settings.browser,
        connectivity=connectivity_service,
        search_window=search_window,
    )
    # 작업 실행기가 잰 GPU 메모리와 운영 모드, 대화 모델을 읽습니다(시스템 판, PC 상태 조회).
    system_overview_service = SystemOverviewService(
        session_factory=session_factory, gpu=settings.gpu
    )
    # 알람과 예약: 화면(예약 창)과 음성(예약 도구)이 함께 씁니다. 시각이 되면 작업 실행기가 수행합니다.
    schedule_service = ScheduleService(
        session_factory=session_factory, timezone=settings.app.timezone
    )
    host_control_service = HostControlService(host=host_connection_service)
    # GPU를 양보하는 방식과 양보할 프로그램(설정 창의 운영 모드 탭). 운영 모드는 작업 실행기가 바꿉니다(NF-03).
    yield_settings_service = YieldSettingsService(
        session_factory=session_factory, control=host_control_service
    )
    # 조용한 시간: 그 시간에는 알람만 울리고, 그 밖의 안내는 화면에만 알립니다(설정 창의 조용한 시간 탭).
    quiet_hours_service = QuietHoursService(
        session_factory=session_factory, timezone=settings.app.timezone
    )
    # 말하는 속도와 음량(VR-14). 조용한 시간에는 작게 말합니다(VR-16).
    voice_output_service = VoiceOutputService(
        session_factory=session_factory,
        quiet=quiet_hours_service,
        quiet_volume_ratio=settings.voice.quiet_volume_ratio,
    )
    # 설정 창의 화면 탭: 전체 화면 프로그램 위에 띄울지, 화면 캡처에 넣을지, 마크를 띄울 모니터는 호스트 에이전트가 쓰고, 바꾼 값은 적어 두었다가 다시 붙을 때 알립니다.
    display_options_service = DisplayOptionsService(
        session_factory=session_factory,
        control=host_control_service,
        connection=host_connection_service,
    )
    # 같은 서비스로 말을 들은 프라이데이 화면도 다른 모니터로 옮깁니다(move_friday_screen).
    # 켤 때의 브리핑: 인사, 정한 지역의 날씨, 오늘 남은 할 일을 말합니다(PRO-03). 말할 틈은 예약 알림이 고르고,
    # 음성 합성 서버의 상태는 첫 설정의 탐침으로 묻습니다. 둘 다 아래에서 만들므로 부를 때 찾습니다.
    weather_source: WeatherSource = (
        weather
        if weather is not None
        else OpenMeteoWeather(
            geocoding_url=settings.briefing.weather_geocoding_url,
            forecast_url=settings.briefing.weather_forecast_url,
            timeout_seconds=settings.briefing.weather_timeout_seconds,
        )
    )

    async def can_brief() -> bool:
        """호스트 에이전트가 붙고 음성 합성이 준비돼 지금 말할 수 있는지 봅니다."""
        if not host_connection_service.is_connected:
            return False
        state = await speech_server_probe.read_state(SpeechServerKind.TTS)
        return state is SpeechEngineState.READY

    def announce_briefing(text: str) -> None:
        """브리핑을 예약 알림의 안내 길로 맡깁니다. 그때만 뜻이 있어 듣지 못했어도 다시 알리지 않습니다."""
        schedule_notice_service.announce(text, is_kept=False)

    briefing_service = BriefingService(
        settings=settings.briefing,
        timezone=settings.app.timezone,
        weather=weather_source,
        store=SettingsBriefingStore(session_factory=session_factory),
        today=ScheduleTodayReader(session_factory=session_factory, timezone=settings.app.timezone),
        announce=announce_briefing,
        is_ready=can_brief,
    )
    procedure_service = ProcedureService(session_factory=session_factory)
    tool_registry = ToolRegistry(
        create_builtin_tools(
            memory=memory_service,
            feedback=feedback_service,
            web=web_service,
            operations=WebOperationService(browser=web_operator, guard=web_guard),
            host=host_control_service,
            display=display_service,
            voice_output=voice_output_service,
            overview=system_overview_service,
            schedules=schedule_service,
            procedures=procedure_service,
            history=ConversationSearchService(session_factory=session_factory),
            jobs=UnfinishedJobReader(session_factory=session_factory),
            display_options=display_options_service,
            timezone=settings.app.timezone,
        )
        + create_briefing_tools(briefing=briefing_service)
    )
    # 올바른 도구 호출(TR-09)로 적은 이름이 등록된 도구인지 확인하게 잇습니다.
    feedback_service.use_tool_lookup(lambda name: tool_registry.get(name) is not None)
    # MCP 서버: 사용자가 도구 창에서 더하고 검토한 서버의 도구만 같은 등록부에 올립니다(EX-03).
    if mcp_connector is None:
        mcp_connector = SdkMcpConnector(
            connect_timeout_seconds=settings.mcp.connect_timeout_seconds
        )
    mcp_connection_service = McpConnectionService(mcp_connector)
    mcp_server_service = McpServerService(
        session_factory=session_factory,
        connections=mcp_connection_service,
        registry=tool_registry,
        settings=settings.mcp,
        tool_timeout_seconds=settings.tools.mcp_timeout_seconds,
    )
    # 도구가 다룬 창을 화면에 알립니다(UI-16).
    operating_mark_service = OperatingMarkService(
        stream=status_stream_service, hold_seconds=settings.tools.operating_mark_seconds
    )
    tool_gateway_service = ToolGatewayService(
        registry=tool_registry,
        approvals=approval_service,
        activities=activity_service,
        settings=settings.tools,
        voice=voice_session_service,
        operating=operating_mark_service,
    )
    data_storage = (
        storage if storage is not None else LocalFileStorage(settings.storage.resolved_root)
    )
    # 학습 데이터 묶음의 목록과 만들기 요청. 파일은 작업 실행기가 만듭니다(TR-06).
    dataset_export_service = DatasetExportService(
        session_factory=session_factory,
        storage=data_storage,
        local_paths=data_storage if isinstance(data_storage, LocalFileStorage) else None,
    )
    # 백업의 지금 상태와 "지금 백업" 요청. 백업 파일은 작업 실행기가 만듭니다(NF-19).
    backup_service = BackupService(
        session_factory=session_factory,
        files=data_storage if isinstance(data_storage, LocalFileStorage) else None,
        settings=settings.backup,
    )
    # 턴마다 모델에 넣은 입력의 전문을 Data Storage에 남기고, 기한이 지나면 치웁니다(TR-07).
    input_record_service = InputRecordService(
        session_factory=session_factory,
        storage=data_storage,
        feedback=feedback_service,
        settings=settings.feedback,
    )
    # 모은 기록(표본, 평가, 입력의 전문)을 한꺼번에 지웁니다(TR-13).
    collected_record_service = CollectedRecordService(
        session_factory=session_factory, input_records=input_record_service
    )
    slot_runtime_service = SlotRuntimeService(
        session_factory=session_factory,
        engines=engine_provider,
        trace_sink=DatabaseTraceSink(session_factory),
        input_sink=input_record_service,
        tools=tool_gateway_service,
    )
    # 그림 파일과 PDF를 읽는 도구도 자리의 모델을 부르므로, 자리 서비스가 생긴 뒤에 더합니다(VI-03).
    document_service = DocumentService(
        host=host_control_service, slots=slot_runtime_service, settings=settings.documents
    )
    for document_tool in create_document_tools(
        documents=document_service, settings=settings.documents
    ):
        tool_registry.register(document_tool)
    # 화면을 보는 도구는 자리의 모델을 부르므로, 자리 서비스가 생긴 뒤에 등록부에 더합니다(VI-01).
    screen_service = ScreenService(
        host=host_control_service,
        storage=data_storage,
        slots=slot_runtime_service,
        settings=settings.screen,
    )
    screen_operation_service = ScreenOperationService(
        screen=screen_service,
        host=host_control_service,
        settings=settings.screen,
        marks=operating_mark_service,
    )
    screen_tools = create_screen_tools(
        screen=screen_service, operation=screen_operation_service, settings=settings.screen
    )
    for screen_tool in screen_tools:
        tool_registry.register(screen_tool)
    conversation_service = ConversationService(
        session_factory=session_factory,
        slot_runtime=slot_runtime_service,
        memory=memory_service,
        voice=voice_session_service,
        tools=tool_gateway_service,
        input_records=input_record_service,
        timezone=settings.app.timezone,
        call_name=user_profile_service.call_name,
    )
    # 음성 턴: 호스트 에이전트가 넘긴 말을 글로 바꾸고, 답을 문장 단위로 음성으로 만들어 돌려보냅니다.
    # 정해 둔 안내는 미리 소리로 만들어 둡니다. 음성 합성 서버를 쓸 수 없을 때 이 소리로 말합니다(VR-02).
    notice_voice_service = NoticeVoiceService(
        storage=data_storage,
        synthesizer=speech_synthesizer,
        texts=(
            *voice_phrases.FIXED_NOTICES,
            *alarm_phrases.FIXED_NOTICES,
            *job_phrases.FIXED_NOTICES,
        ),
        retry_seconds=settings.voice.notice_prepare_retry_seconds,
    )
    speech_service = SpeechService(
        host=host_connection_service,
        voice=voice_session_service,
        stream=status_stream_service,
        synthesizer=speech_synthesizer,
        playback_margin_seconds=settings.voice.playback_margin_seconds,
        style=voice_output_service.style,
        notice_voices=notice_voice_service,
        logs_text=settings.logging.speech_text,
    )
    # 긴 답은 끝까지 읽지 않고, 모델이 한 번 더 줄인 말만 들려줍니다.
    spoken_answer_service = SpokenAnswerService(settings=settings.voice)
    # 화면에 글로 물은 답도, 설정을 켜 두었으면 소리 내어 읽습니다(VR-20).
    typed_answer_voice_service = TypedAnswerVoiceService(
        speech=speech_service,
        voice=voice_session_service,
        host=host_connection_service,
        output=voice_output_service,
        spoken_answers=spoken_answer_service,
    )
    # 울리는 알람을 끄고 미룹니다. 울리는 일은 작업 실행기가 수행 기록을 보고 맡습니다(SC-02).
    alarm_service = AlarmService(
        session_factory=session_factory,
        settings=settings.alarm,
        call_name=settings.voice.call_name,
    )
    # 울리는 알람과 알림을 화면에 알리고, 알림과 놓친 예약, 끝난 작업을 말로 알립니다(SC-03, SC-06, AG-06).
    # 듣지 못한 보고는 적어 두었다가 다음 대화에서 다시 알립니다(VR-12).
    job_report_service = JobReportService(session_factory=session_factory)
    schedule_notice_service = ScheduleNoticeService(
        session_factory=session_factory,
        speech=speech_service,
        voice=voice_session_service,
        host=host_connection_service,
        stream=status_stream_service,
        alarms=alarm_service,
        quiet=quiet_hours_service,
        settings=settings.alarm,
        unheard=UnheardReportService(session_factory=session_factory),
        reports=(job_report_service.collect,),
    )
    # 명령 예약: 시각이 되면 사람 없이 수행하고, 결과를 기록하고 말로 알립니다(SC-04).
    unattended_turn_service = UnattendedTurnService(
        slot_runtime=slot_runtime_service,
        memory=memory_service,
        tools=tool_gateway_service,
        timezone=settings.app.timezone,
        call_name=user_profile_service.call_name,
    )
    schedule_command_service = ScheduleCommandService(
        session_factory=session_factory,
        turns=unattended_turn_service,
        power_off=PowerOffService(host=host_control_service, schedules=schedule_service),
        notices=schedule_notice_service,
        settings=settings.schedules,
    )
    voice_turn_service = VoiceTurnService(
        host=host_connection_service,
        voice=voice_session_service,
        speech=speech_service,
        conversations=conversation_service,
        recognizer=speech_recognizer,
        stream=status_stream_service,
        settings=settings.voice,
        approvals=approval_service,
        alarms=alarm_service,
        operating_mode=build_operating_mode_reader(session_factory),
        spoken_answers=spoken_answer_service,
        on_heard=schedule_notice_service.conversation_started,
        on_stopped=schedule_notice_service.speech_stopped,
        on_content_to_see=display_service.show_visual_content,
    )

    model_service = ModelService(session_factory=session_factory, storage=data_storage)
    model_upload_service = ModelUploadService(
        session_factory=session_factory,
        storage=data_storage,
        models=model_service,
        settings=settings.upload_link,
    )
    slot_service = SlotService(
        session_factory=session_factory,
        gpu=settings.gpu,
        speech_reserved_mb=settings.gpu_speech_reserved_mb,
    )

    # 첫 설정 화면의 "마이크와 스피커" 단계: 호스트 에이전트의 소리 장치를 보고 바꿉니다(UI-18).
    audio_device_service = AudioDeviceService(
        session_factory=session_factory,
        control=host_control_service,
        connection=host_connection_service,
    )

    # 설정 창의 단축키 탭: 등록은 호스트 에이전트가 하고, 바꾼 키는 적어 두었다가 다시 붙을 때 알립니다.
    hotkey_settings_service = HotkeySettingsService(
        session_factory=session_factory,
        control=host_control_service,
        connection=host_connection_service,
    )

    # 설정 창의 음성 탭: 호출어 감도와 이어서 듣는 시간은 호스트 에이전트가 쓰고, 바꾼 값은 적어 두었다가 다시 붙을 때 알립니다.
    listening_settings_service = ListeningSettingsService(
        session_factory=session_factory,
        control=host_control_service,
        connection=host_connection_service,
    )

    # 첫 설정 화면의 "자동 시작" 단계: Windows의 설정은 호스트 에이전트가, 시작할 때의 모드는 백엔드가 맡습니다.
    startup_service = StartupService(session_factory=session_factory, control=host_control_service)

    # 첫 설정 화면: 이 PC의 점검과 모델의 상태를 저마다 맡은 쪽에 물어 모읍니다(UI-18).
    speech_server_probe = (
        speech_probe if speech_probe is not None else HttpSpeechServerProbe(settings.speech_link)
    )
    setup_service = SetupService(
        session_factory=session_factory,
        host=host_connection_service,
        # 첫 설정을 마치면 호출 연습(호출어에 응답음만)을 끄고 평소처럼 듣게 합니다.
        on_completed=listening_settings_service.end_wake_trial,
        slots=slot_service,
        overview=system_overview_service,
        space=data_storage if isinstance(data_storage, LocalFileStorage) else None,
        chrome=(
            chrome_locator
            if chrome_locator is not None
            else InstalledChromeLocator(settings.browser)
        ),
        speech=speech_server_probe,
        speech_names=SpeechModelNames(
            stt=settings.stt.model,
            tts=settings.tts.engine_name,
            tts_is_configured=settings.tts.can_speak,
        ),
    )

    app.state.settings = settings
    app.state.engine = database_engine
    app.state.session_factory = session_factory
    app.state.slot_runtime_service = slot_runtime_service
    app.state.screen_service = screen_service
    app.state.document_service = document_service
    app.state.conversation_service = conversation_service
    app.state.memory_service = memory_service
    app.state.feedback_service = feedback_service
    app.state.sample_service = sample_service
    app.state.export_preview_service = export_preview_service
    app.state.dataset_export_service = dataset_export_service
    app.state.backup_service = backup_service
    app.state.input_record_service = input_record_service
    app.state.collected_record_service = collected_record_service
    app.state.schedule_service = schedule_service
    app.state.procedure_service = procedure_service
    app.state.alarm_service = alarm_service
    app.state.schedule_notice_service = schedule_notice_service
    app.state.schedule_command_service = schedule_command_service
    app.state.unattended_turn_service = unattended_turn_service
    app.state.host_control_service = host_control_service
    app.state.tool_registry = tool_registry
    app.state.tool_gateway_service = tool_gateway_service
    app.state.mcp_server_service = mcp_server_service
    app.state.approval_service = approval_service
    app.state.activity_service = activity_service
    app.state.model_service = model_service
    app.state.model_upload_service = model_upload_service
    app.state.slot_service = slot_service
    model_eval_service = ModelEvalService(session_factory=session_factory, slots=slot_service)
    app.state.model_eval_service = model_eval_service
    app.state.host_connection_service = host_connection_service
    app.state.status_stream_service = status_stream_service
    app.state.voice_session_service = voice_session_service
    app.state.voice_turn_service = voice_turn_service
    app.state.notice_voice_service = notice_voice_service
    # 작업 창의 취소. 주인이 있는 작업(가져오기, 묶음 만들기, 평가)은 주인의 기록도 함께 고칩니다.
    app.state.job_service = JobService(
        session_factory=session_factory,
        owners={
            JobKind.MODEL_IMPORT: model_service,
            JobKind.DATASET_EXPORT: dataset_export_service,
            JobKind.MODEL_EVAL: model_eval_service,
        },
    )
    app.state.speech_service = speech_service
    app.state.typed_answer_voice_service = typed_answer_voice_service
    app.state.display_service = display_service
    app.state.browser_window_service = BrowserWindowService(operator=web_operator)
    app.state.ui_settings_service = ui_settings_service
    app.state.user_profile_service = user_profile_service
    app.state.window_position_service = window_position_service
    app.state.permission_settings_service = permission_settings_service
    app.state.quiet_hours_service = quiet_hours_service
    app.state.voice_output_service = voice_output_service
    app.state.health_service = health_service
    app.state.system_overview_service = system_overview_service
    app.state.yield_settings_service = yield_settings_service
    app.state.setup_service = setup_service
    app.state.audio_device_service = audio_device_service
    app.state.startup_service = startup_service
    app.state.hotkey_settings_service = hotkey_settings_service
    app.state.listening_settings_service = listening_settings_service
    app.state.display_options_service = display_options_service
    app.state.connectivity_service = connectivity_service

    # 화면이 직접 부르는 길은 파일 올리기(IF-10)뿐이라, 웹 서버의 출처와 올리기에 쓰는 방식만 엽니다.
    # 다른 경로는 서비스 토큰이 없으면 어차피 거절됩니다.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_endpoint.http_base_url],
        allow_methods=["PUT"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(system.router)
    app.include_router(setup.router)
    app.include_router(audio_devices.router)
    app.include_router(startup.router)
    app.include_router(hotkey_settings.router)
    app.include_router(listening_settings.router)
    app.include_router(display_options.router)
    app.include_router(host_link.router)
    app.include_router(conversations.router)
    app.include_router(memories.router)
    app.include_router(feedback.router)
    app.include_router(training_samples.router)
    app.include_router(dataset_exports.router)
    app.include_router(backups.router)
    app.include_router(browser_window.router)
    app.include_router(approvals.router)
    app.include_router(activities.router)
    app.include_router(tools.router)
    app.include_router(mcp_servers.router)
    app.include_router(schedules.router)
    app.include_router(procedures.router)
    app.include_router(alarms.router)
    app.include_router(models.router)
    app.include_router(model_uploads.router)
    app.include_router(voice_status.router)
    app.include_router(voice_session.router)
    app.include_router(display.router)
    app.include_router(ui_settings.router)
    app.include_router(user_profile.router)
    app.include_router(window_positions.router)
    app.include_router(permission_settings.router)
    app.include_router(yield_settings.router)
    app.include_router(quiet_hours.router)
    app.include_router(voice_output.router)
    app.include_router(jobs.router)
    return app
