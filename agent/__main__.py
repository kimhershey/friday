"""
@file __main__.py
@description 호스트 에이전트(EU-03)의 실행 진입점입니다. 저장소 루트에서 `python -m agent`로 띄웁니다.
@module agent.__main__

지금은 백엔드와의 연결만 유지합니다. 음성 대화(`agent.voice.voice_session`)는 마이크, 스피커,
호출어·말소리 감지의 구현이 생기면 여기서 조립합니다. PC 제어, 화면, 상태 표시도 해당 구현 단계에서 더합니다.
"""

import asyncio
import logging
import signal
from types import FrameType

from agent.link.backend_link import BackendLink
from agent.link.websocket_connector import WebSocketConnector
from agent.settings import AgentSettings, load_agent_settings
from shared.logging.setup import configure_logging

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


async def run(settings: AgentSettings) -> None:
    """
    호스트 에이전트를 돌립니다.

    @param settings: 검증된 호스트 에이전트 설정
    """
    link_settings = settings.backend_link
    backend_link = BackendLink(
        connector=WebSocketConnector(),
        ws_base_url=settings.backend_endpoint.ws_base_url,
        service_token=link_settings.token.get_secret_value(),
        heartbeat_seconds=link_settings.heartbeat_seconds,
        reconnect_min_seconds=link_settings.reconnect_min_seconds,
        reconnect_max_seconds=link_settings.reconnect_max_seconds,
    )

    stop_event = asyncio.Event()
    _install_stop_signals(stop_event)
    logger.info("호스트 에이전트 시작")
    try:
        await backend_link.run(stop_event)
    finally:
        logger.info("호스트 에이전트 종료")


def main() -> None:
    """설정을 읽고 호스트 에이전트를 띄웁니다."""
    settings = load_agent_settings()
    settings.register_secrets()
    configure_logging("agent", settings.logging)
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
