"""
@file settings.py
@description 호스트 에이전트 — 호스트 에이전트(EU-03)가 읽는 설정 묶음을 한데 모읍니다.
@module agent.settings
"""

from dataclasses import dataclass

from shared.config.settings import (
    AgentAudioSettings,
    AgentBackendLinkSettings,
    AgentDisplaySettings,
    AgentPowerSettings,
    AgentScreenSettings,
    AgentStatusSettings,
    AgentVoiceSettings,
    AgentWakeSettings,
    AlarmSettings,
    AppSettings,
    BackendEndpointSettings,
    LoggingSettings,
    SchedulerAgentLinkSettings,
    ScreenAccessSettings,
    WebEndpointSettings,
)
from shared.logging.redaction import register_secret


@dataclass(frozen=True)
class AgentSettings:
    """
    호스트 에이전트가 쓰는 설정 묶음. DB 묶음은 읽지 않습니다.

    @param app: 실행 환경과 표시 언어
    @param logging: 로그 설정
    @param backend_endpoint: 백엔드(EU-02)의 주소
    @param backend_link: IF-03(호스트 에이전트 ↔ 백엔드)의 서비스 토큰과 재연결 간격
    @param voice: 듣기 상태를 정하는 시간 값
    @param wake: 호출어와 말소리를 가리는 값
    @param audio: 소리 장치
    @param power: 전원 동작에 쓰는 시간 값
    @param screen: 화면을 찍을 때 쓰는 값
    @param status: 트레이와 전역 단축키
    @param scheduler_link: IF-08(작업 실행기 ↔ 호스트 에이전트)의 주소와 서비스 토큰
    @param alarm: 알람음의 크기와 스스로 그치는 한도
    @param display: 프라이데이가 띄우는 창
    @param web_endpoint: 웹 서버(EU-01)의 주소. 창이 여는 주소에 씁니다.
    @param screen_access: 작업 실행기가 준 화면 토큰
    """

    app: AppSettings
    logging: LoggingSettings
    backend_endpoint: BackendEndpointSettings
    backend_link: AgentBackendLinkSettings
    voice: AgentVoiceSettings
    wake: AgentWakeSettings
    audio: AgentAudioSettings
    power: AgentPowerSettings
    screen: AgentScreenSettings
    status: AgentStatusSettings
    scheduler_link: SchedulerAgentLinkSettings
    alarm: AlarmSettings
    display: AgentDisplaySettings
    web_endpoint: WebEndpointSettings
    screen_access: ScreenAccessSettings

    def register_secrets(self) -> None:
        """읽은 비밀 값을 로그 가리개에 등록합니다(규칙 8)."""
        register_secret(self.backend_link.token.get_secret_value())
        register_secret(self.scheduler_link.token.get_secret_value())
        for token in (self.screen_access.main_token, self.screen_access.overlay_token):
            if token is not None:
                register_secret(token.get_secret_value())


def load_agent_settings() -> AgentSettings:
    """
    환경변수에서 호스트 에이전트 설정을 읽고 검증합니다.

    @returns: 검증된 설정 묶음
    """
    return AgentSettings(
        app=AppSettings(),
        logging=LoggingSettings(),
        backend_endpoint=BackendEndpointSettings(),
        backend_link=AgentBackendLinkSettings(),
        voice=AgentVoiceSettings(),
        wake=AgentWakeSettings(),
        audio=AgentAudioSettings(),
        power=AgentPowerSettings(),
        screen=AgentScreenSettings(),
        status=AgentStatusSettings(),
        scheduler_link=SchedulerAgentLinkSettings(),
        alarm=AlarmSettings(),
        display=AgentDisplaySettings(),
        web_endpoint=WebEndpointSettings(),
        screen_access=ScreenAccessSettings(),
    )
