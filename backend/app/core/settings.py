"""
@file settings.py
@description 기반(SVC-CORE-01) — 백엔드가 읽는 설정 묶음을 한데 모읍니다.
@module backend.app.core.settings
"""

from dataclasses import dataclass

from shared.config.settings import (
    AgentBackendLinkSettings,
    AppSettings,
    BackendEndpointSettings,
    DatabaseSettings,
    EngineLinkSettings,
    LoggingSettings,
    WebBackendLinkSettings,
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
    """

    app: AppSettings
    logging: LoggingSettings
    endpoint: BackendEndpointSettings
    database: DatabaseSettings
    web_link: WebBackendLinkSettings
    agent_link: AgentBackendLinkSettings
    engine_link: EngineLinkSettings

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
    return BackendSettings(
        app=AppSettings(),
        logging=LoggingSettings(),
        endpoint=BackendEndpointSettings(),
        database=DatabaseSettings(),
        web_link=WebBackendLinkSettings(),
        agent_link=AgentBackendLinkSettings(),
        engine_link=EngineLinkSettings(),
    )
