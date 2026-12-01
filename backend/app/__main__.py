"""
@file __main__.py
@description 백엔드(EU-02)의 실행 진입점입니다. 저장소 루트에서 `python -m backend.app`으로 띄웁니다.
@module backend.app.__main__
"""

import uvicorn

from backend.app.core.app import create_app
from backend.app.core.settings import load_backend_settings
from shared.logging.setup import configure_logging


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
    )


if __name__ == "__main__":
    main()
