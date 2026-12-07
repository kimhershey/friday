"""
@file webrtc_echo_engine.py
@description 소리(HST-AUD-03) — WebRTC의 소리 처리 모듈로 반향을 지우는 어댑터입니다.
@module agent.audio.webrtc_echo_engine

WebRTC의 소리 처리 모듈(반향 제거 AEC3)은 livekit 꾸러미에 든 것을 씁니다. livekit은 이 파일에서만 부릅니다(규칙 7).
통화 기능은 쓰지 않고 이 PC 밖으로 나가는 연결도 없습니다. 스피커와 마이크 사이의 늦어짐은 모듈이 스스로 찾습니다.
"""

import logging
from typing import Any

from agent.audio.echo_path import ECHO_FRAME_SAMPLES, ECHO_SAMPLE_RATE
from agent.audio.ports import EchoEngine

logger = logging.getLogger(__name__)

_CHANNELS = 1


class WebRtcEchoEngine:
    """WebRTC의 소리 처리 모듈로 `EchoEngine` 약속을 지킵니다."""

    def __init__(self, rtc: Any) -> None:
        """
        @param rtc: livekit의 rtc 모듈
        """
        self._rtc = rtc
        # 반향 제거와, 낮게 웅웅거리는 소리를 거르는 필터만 켭니다. 소음 줄이기와 크기 맞추기는 켜지 않습니다.
        self._module = rtc.AudioProcessingModule(echo_cancellation=True, high_pass_filter=True)

    def render(self, frame: bytes) -> None:
        """스피커로 나가는 소리 한 토막을 알립니다."""
        self._module.process_reverse_stream(self._frame(frame))

    def capture(self, frame: bytes) -> bytes:
        """마이크의 소리 한 토막에서 스피커의 소리를 지웁니다."""
        processed = self._frame(frame)
        self._module.process_stream(processed)
        return bytes(processed.data)

    def _frame(self, frame: bytes) -> Any:
        # 모듈이 받은 자리에 바로 고쳐 쓰므로 고칠 수 있는 복사본을 넘깁니다.
        return self._rtc.AudioFrame(
            bytearray(frame), ECHO_SAMPLE_RATE, _CHANNELS, ECHO_FRAME_SAMPLES
        )


def build_echo_engine() -> EchoEngine | None:
    """
    반향 제거 엔진을 만듭니다.

    @returns: 엔진. 이 PC에서 소리 처리 모듈을 읽지 못하면 None(반향 제거 없이 돕니다)
    """
    try:
        from livekit import rtc

        return WebRtcEchoEngine(rtc)
    except Exception as error:
        # 꾸러미가 없거나, 든 프로그램을 이 PC에서 읽지 못하는 경우입니다.
        logger.warning("반향 제거를 쓸 수 없어 끄고 돕니다: %s", type(error).__name__)
        return None
