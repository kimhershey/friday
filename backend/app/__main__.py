"""
@file __main__.py
@description 백엔드(EU-02)의 실행 진입점입니다. 저장소 루트에서 `python -m backend.app`으로 띄웁니다.
@module backend.app.__main__
"""

import uvicorn

from backend.app.core.app import create_app
from backend.app.core.settings import load_backend_settings
from shared.logging.setup import configure_logging

# 끝낼 때 열려 있는 요청을 기다리는 시간(초). 화면의 상태 스트림은 끝이 없는 연결이라,
# 이 시간이 지나면 끊고 내려갑니다.
_GRACEFUL_SHUTDOWN_SECONDS = 3


def main() -> None:
    """설정을 읽고 백엔드를 띄웁니다. 주소와 포트는 환경변수에서 받습니다(규칙 9)."""
    settings = load_backend_settings()
    settings.register_secrets()
    configure_logging("backend", settings.logging)

    uvicorn.run(
        create_app(settings),
        host=settings.endpoint.host,
        port=settings.endpoint.port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
