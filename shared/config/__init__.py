"""
@file __init__.py
@description 설정(CMN-CFG) — 환경변수를 기능별 묶음으로 읽고 검증합니다.
@module shared.config
"""

from shared.config.paths import PROJECT_ROOT, resolve_project_path
from shared.config.settings import (
    AgentBackendLinkSettings,
    AgentPowerSettings,
    AgentScreenSettings,
    AgentVoiceSettings,
    AppSettings,
    BackendEndpointSettings,
    DatabaseSettings,
    LoggingSettings,
    StorageSettings,
    WatchSettings,
    WebBackendLinkSettings,
    WebEndpointSettings,
)

__all__ = [
    "PROJECT_ROOT",
    "AgentBackendLinkSettings",
    "AgentPowerSettings",
    "AgentScreenSettings",
    "AgentVoiceSettings",
    "AppSettings",
    "BackendEndpointSettings",
    "DatabaseSettings",
    "LoggingSettings",
    "StorageSettings",
    "WatchSettings",
    "WebBackendLinkSettings",
    "WebEndpointSettings",
    "resolve_project_path",
]
