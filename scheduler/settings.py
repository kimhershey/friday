"""
@file settings.py
@description 작업 실행기 — 본체(EU-04)가 읽는 설정 묶음을 한데 모읍니다.
@module scheduler.settings
"""

from dataclasses import dataclass

from shared.config.settings import (
    AppSettings,
    BackendEndpointSettings,
    LoggingSettings,
    WatchSettings,
    WebEndpointSettings,
)


@dataclass(frozen=True)
class SchedulerSettings:
    """
    작업 실행기 본체가 쓰는 설정 묶음.

    @param app: 실행 환경과 표시 언어
    @param logging: 로그 설정
    @param watch: 프로세스 감시의 주기와 재시작 정책
    @param web_endpoint: 웹 서버(EU-01)의 주소
    @param backend_endpoint: 백엔드(EU-02)의 주소
    """

    app: AppSettings
    logging: LoggingSettings
    watch: WatchSettings
    web_endpoint: WebEndpointSettings
    backend_endpoint: BackendEndpointSettings


def load_scheduler_settings() -> SchedulerSettings:
    """
    환경변수에서 작업 실행기 설정을 읽고 검증합니다.

    @returns: 검증된 설정 묶음
    """
    return SchedulerSettings(
        app=AppSettings(),
        logging=LoggingSettings(),
        watch=WatchSettings(),
        web_endpoint=WebEndpointSettings(),
        backend_endpoint=BackendEndpointSettings(),
    )
