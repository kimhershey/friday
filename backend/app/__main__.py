"""
@file __main__.py
@description 백엔드(EU-02)의 실행 진입점입니다. 저장소 루트에서 `python -m backend.app`으로 띄웁니다.
@module backend.app.__main__
"""

import asyncio
from collections.abc import Callable
from types import FrameType

import uvicorn

from backend.app.core.app import create_app
from backend.app.core.settings import load_backend_settings
from backend.app.services.status_stream_service import StatusStreamService
from shared.logging.setup import configure_logging

# 끝낼 때 열려 있는 요청을 기다리는 시간(초). 답을 만들던 요청이 이 시간 안에 끝나지 않으면 끊고 내려갑니다.
_GRACEFUL_SHUTDOWN_SECONDS = 3


class _BackendServer(uvicorn.Server):
    """끝내라는 신호를 받으면 끝이 없는 연결(상태 스트림)부터 닫는 서버."""

    def __init__(self, config: uvicorn.Config, *, on_exit: Callable[[], None]) -> None:
        """
        @param config: 서버 설정
        @param on_exit: 끝내라는 신호를 받았을 때 한 번 부를 함수
        """
        super().__init__(config)
        self._on_exit = on_exit

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        # 신호 처리기 안이므로, 돌고 있는 이벤트 루프에 넘겨 그 안에서 부르게 합니다.
        try:
            asyncio.get_running_loop().call_soon_threadsafe(self._on_exit)
        except RuntimeError:
            self._on_exit()
        super().handle_exit(sig, frame)


def main() -> None:
    """설정을 읽고 백엔드를 띄웁니다. 주소와 포트는 환경변수에서 받습니다(규칙 9)."""
    settings = load_backend_settings()
    settings.register_secrets()
    configure_logging("backend", settings.logging)

    app = create_app(settings)
    status_stream: StatusStreamService = app.state.status_stream_service
    config = uvicorn.Config(
        app,
        host=settings.endpoint.host,
        port=settings.endpoint.port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_SECONDS,
    )
    _BackendServer(config, on_exit=status_stream.close).run()


if __name__ == "__main__":
    main()
