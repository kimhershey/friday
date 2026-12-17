"""
@file settings.py
@description 기반(SVC-CORE-01) — 백엔드가 읽는 설정 묶음을 한데 모읍니다.
@module backend.app.core.settings
"""

from dataclasses import dataclass

from shared.config.settings import (
    AgentBackendLinkSettings,
    AlarmSettings,
    AppSettings,
    BackendEndpointSettings,
    BackupSettings,
    BriefingSettings,
    BrowserSettings,
    DatabaseSettings,
    DocumentSettings,
    EngineLinkSettings,
    FeedbackSettings,
    GpuSettings,
    LoggingSettings,
    McpSettings,
    ScheduleClockSettings,
    ScreenSettings,
    SpeechLinkSettings,
    SpeechServerSettings,
    StorageSettings,
    SttEngineSettings,
    ToolGatewaySettings,
    TtsEngineSettings,
    UploadLinkSettings,
    VoiceSettings,
    WebBackendLinkSettings,
    WebEndpointSettings,
    speech_gpu_reserve_mb,
)
from shared.logging.redaction import register_secret


@dataclass(frozen=True)
class BackendSettings:
    """
    백엔드(EU-02)가 쓰는 설정 묶음.

    @param app: 실행 환경과 표시 언어
    @param logging: 로그 설정
    @param endpoint: 백엔드가 여는 주소
    @param database: PostgreSQL 접속 정보
    @param web_link: IF-02(웹 → 백엔드)의 서비스 토큰
    @param agent_link: IF-03(호스트 에이전트 ↔ 백엔드)의 서비스 토큰
    @param engine_link: IF-06(백엔드 → 추론 서버)의 주소와 제한 시간
    @param speech_link: IF-07(백엔드 → 음성 인식·합성 서버)의 주소와 제한 시간
    @param voice: 음성 대화의 한도
    @param alarm: 알람을 미루는 시간의 기본값과 한도
    @param briefing: 켤 때 하는 인사 브리핑(지역, 다시 하지 않는 간격)
    @param schedules: 예약을 살피는 간격과, 명령 예약을 수행하는 시간의 한도
    @param tools: 도구 게이트웨이와 승인의 한도
    @param browser: 웹 검색과 페이지 읽기에 쓰는 Chrome의 설정
    @param mcp: MCP 서버 연동의 한도와 위치
    @param screen: 화면 보기와 화면 조작의 한도
    @param documents: 그림 파일과 PDF 읽기의 한도
    @param feedback: 피드백 수집의 초기값
    @param web_endpoint: 웹 서버의 주소. 화면이 직접 올리는 요청(IF-10)의 출처를 이 주소로만 받습니다.
    @param upload_link: IF-10(화면 → 백엔드 올리기)의 표와 크기 한도
    @param storage: Data Storage의 루트 위치
    @param gpu: GPU 메모리의 전체 크기와 운영 모드별 예산
    @param backup: 자동 백업을 하는 시와 남겨 두는 수
    @param gpu_speech_reserved_mb: 음성 서버의 몫으로 GPU 메모리 예산에서 떼어 두는 크기(MB). 환경변수에서 센 값입니다.
    @param stt: 음성 인식 서버의 설정. 백엔드는 화면에 보일 모델의 이름만 읽습니다.
    @param tts: 음성 합성 서버의 설정. 백엔드는 모델의 이름과, 서버를 띄울 설정을 적었는지만 읽습니다.
    """

    app: AppSettings
    logging: LoggingSettings
    endpoint: BackendEndpointSettings
    database: DatabaseSettings
    web_link: WebBackendLinkSettings
    agent_link: AgentBackendLinkSettings
    engine_link: EngineLinkSettings
    speech_link: SpeechLinkSettings
    voice: VoiceSettings
    alarm: AlarmSettings
    briefing: BriefingSettings
    schedules: ScheduleClockSettings
    tools: ToolGatewaySettings
    browser: BrowserSettings
    mcp: McpSettings
    screen: ScreenSettings
    documents: DocumentSettings
    feedback: FeedbackSettings
    web_endpoint: WebEndpointSettings
    upload_link: UploadLinkSettings
    storage: StorageSettings
    gpu: GpuSettings
    backup: BackupSettings
    stt: SttEngineSettings
    tts: TtsEngineSettings
    gpu_speech_reserved_mb: int = 0

    def register_secrets(self) -> None:
        """읽은 비밀 값을 로그 가리개에 등록해 로그에 남지 않게 합니다(규칙 8)."""
        register_secret(self.database.password.get_secret_value())
        register_secret(self.web_link.token.get_secret_value())
        register_secret(self.agent_link.token.get_secret_value())


def load_backend_settings() -> BackendSettings:
    """
    환경변수에서 백엔드 설정을 읽고 검증합니다.

    @returns: 검증된 설정 묶음
    @raises pydantic.ValidationError: 필요한 값이 없거나 틀렸을 때
    """
    gpu = GpuSettings()
    stt = SttEngineSettings()
    tts = TtsEngineSettings()
    return BackendSettings(
        app=AppSettings(),
        logging=LoggingSettings(),
        endpoint=BackendEndpointSettings(),
        database=DatabaseSettings(),
        web_link=WebBackendLinkSettings(),
        agent_link=AgentBackendLinkSettings(),
        engine_link=EngineLinkSettings(),
        speech_link=SpeechLinkSettings(),
        voice=VoiceSettings(),
        alarm=AlarmSettings(),
        briefing=BriefingSettings(),
        schedules=ScheduleClockSettings(),
        tools=ToolGatewaySettings(),
        browser=BrowserSettings(),
        mcp=McpSettings(),
        screen=ScreenSettings(),
        documents=DocumentSettings(),
        feedback=FeedbackSettings(),
        web_endpoint=WebEndpointSettings(),
        upload_link=UploadLinkSettings(),
        storage=StorageSettings(),
        gpu=gpu,
        backup=BackupSettings(),
        stt=stt,
        tts=tts,
        # 작업 실행기와 같은 환경변수로 같은 값을 셉니다.
        gpu_speech_reserved_mb=speech_gpu_reserve_mb(gpu, SpeechServerSettings(), stt, tts),
    )
