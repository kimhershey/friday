"""
@file pcm_gain.py
@description service 계층(SVC-VOICE-02) — 만든 음성의 크기를 바꾸는 계산입니다(VR-14).
@module backend.app.services.pcm_gain
"""

import numpy as np

# 16비트 정수 소리의 가장 큰 값과 가장 작은 값.
_PCM_MAX = 32_767
_PCM_MIN = -32_768
_SAMPLE_BYTES = 2


def scale_pcm16(audio: bytes, gain: float) -> bytes:
    """
    16비트 정수, 한 채널의 PCM 소리에 크기를 곱합니다. 넘치는 값은 끝 값으로 자릅니다.

    @param audio: 소리(리틀 엔디언)
    @param gain: 곱할 크기(1이면 그대로)
    @returns: 크기를 바꾼 소리. 길이는 같습니다.
    """
    if gain == 1.0 or not audio:
        return audio
    # 표본 단위로 떨어지지 않는 끝의 한 바이트는 그대로 둡니다.
    whole = len(audio) - len(audio) % _SAMPLE_BYTES
    samples = np.frombuffer(audio[:whole], dtype="<i2").astype(np.float32) * gain
    clipped = np.clip(np.rint(samples), _PCM_MIN, _PCM_MAX)
    return clipped.astype("<i2").tobytes() + audio[whole:]
