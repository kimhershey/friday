"""
@file http_speech_server_probe.py
@description 어댑터 — 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)의 상태 확인 경로를 HTTP로 묻습니다(IF-07).
@module backend.app.adapters.http_speech_server_probe

서버를 띄우고 지켜보는 일은 작업 실행기가 합니다. 여기서는 첫 설정의 화면에 보일 상태만 묻습니다.
"""

import httpx
from pydantic import ValidationError

from backend.app.ports.setup_probes import SpeechServerKind
from shared.config.settings import SpeechLinkSettings
from shared.protocol.speech_link import (
    SPEECH_HEALTH_PATH,
    SpeechEngineState,
    SpeechHealthResponse,
)


class HttpSpeechServerProbe:
    """
    음성 서버의 상태를 묻는 어댑터.

    @param settings: IF-07의 주소와 제한 시간(환경변수에서 읽은 값)
    @param transport: HTTP 전송 계층. 테스트에서만 넣습니다.
    """

    def __init__(
        self, settings: SpeechLinkSettings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._urls = {
            SpeechServerKind.STT: f"{settings.stt_base_url}{SPEECH_HEALTH_PATH}",
            SpeechServerKind.TTS: f"{settings.tts_base_url}{SPEECH_HEALTH_PATH}",
        }
        # 이 PC 안의 연결이라 프록시 설정은 읽지 않습니다. 화면을 붙잡지 않게 접속 제한 시간만큼만 기다립니다.
        self._client = httpx.AsyncClient(
            timeout=settings.connect_timeout_seconds, transport=transport, trust_env=False
        )

    async def read_state(self, server: SpeechServerKind) -> SpeechEngineState | None:
        """
        서버 하나의 상태를 묻습니다.

        @param server: 물을 서버
        @returns: 엔진의 상태. 서버에 닿지 못했거나 답을 읽지 못했으면 None
        """
        try:
            response = await self._client.get(self._urls[server])
        except httpx.HTTPError:
            return None

        # 올리는 중이거나 실패했으면 503이지만 본문에는 상태가 있습니다.
        try:
            return SpeechHealthResponse.model_validate_json(response.content).state
        except ValidationError:
            return None

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        await self._client.aclose()
