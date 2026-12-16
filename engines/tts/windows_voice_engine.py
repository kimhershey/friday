"""
@file windows_voice_engine.py
@description 음성 합성 서버 — Windows에 깔린 음성(SAPI)으로 문장을 소리로 바꾸는 엔진입니다(`SynthesisEngine`의 구현).
@module engines.tts.windows_voice_engine

CosyVoice를 따로 준비하지 않은 PC에서도 프라이데이가 말로 답하도록 대신 씁니다. Windows에 기본으로 깔린
한국어 음성(Microsoft Heami)을 쓰므로 모델을 받지 않고, GPU도 쓰지 않습니다. 목소리는 CosyVoice보다 기계음에
가깝지만, 말을 아예 하지 못하는 것보다 낫습니다.

COM 객체는 만든 스레드에서만 쓸 수 있는데 엔진의 메서드는 부를 때마다 다른 스레드에서 불릴 수 있으므로,
문장마다 음성 객체를 새로 만듭니다(문장 하나에 수십 밀리초).
"""

import contextlib
import math
import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

from engines.runtime import EngineLoadError, EngineRunError
from engines.tts.ports import Synthesis

# SAPI의 소리 형식: 22kHz, 16비트, 한 채널(SpeechAudioFormatType.SAFT22kHz16BitMono).
_SAPI_FORMAT_22KHZ_16BIT_MONO = 22
SAMPLE_RATE = 22_050
# 말하기 깃발: 글을 SSML/XML로 읽지 않습니다(SpeechVoiceSpeakFlags.SVSFIsNotXML). "1 < 2" 같은 글도 그대로 읽습니다.
_SPEAK_IS_NOT_XML = 16
# 한국어의 언어 번호(LCID 0x412).
KOREAN_LANGUAGE = "412"
# SAPI의 빠르기는 -10에서 10까지이고, 10이 보통의 약 3배, -10이 약 3분의 1입니다.
_RATE_LIMIT = 10
_RATE_BASE = 3.0

NO_VOICE = (
    "Windows에 한국어 음성이 없습니다. 설정 > 시간 및 언어 > 음성에서 한국어 음성을 추가하거나 "
    "CosyVoice를 설정하십시오."
)
NOT_WINDOWS = "Windows 음성은 Windows에서만 쓸 수 있습니다."

# 글과 SAPI 빠르기를 받아 16비트 PCM을 내주는 함수. 시험에서는 가짜로 바꿉니다.
Speak = Callable[[str, int], bytes]
# 쓸 수 있는 목소리가 있는지 보는 함수.
HasVoice = Callable[[], bool]


def sapi_rate(speed: float) -> int:
    """
    빠르기의 배수를 SAPI의 빠르기(-10~10)로 바꿉니다.

    @param speed: 말하는 빠르기의 배수(1이 보통)
    @returns: SAPI의 빠르기
    """
    if speed <= 0:
        return -_RATE_LIMIT
    rate = round(_RATE_LIMIT * math.log(speed) / math.log(_RATE_BASE))
    return max(-_RATE_LIMIT, min(_RATE_LIMIT, rate))


class WindowsVoiceEngine:
    """
    Windows의 음성(SAPI)으로 말하는 엔진.

    @param speed: 설정한 보통 빠르기(1이 보통). 요청마다 받는 배수와 곱합니다.
    @param language: 고를 목소리의 언어 번호(LCID, 16진수 글)
    @param speak: 글을 소리로 바꾸는 함수. 비우면 SAPI를 씁니다.
    @param has_voice: 목소리가 있는지 보는 함수. 비우면 SAPI에 묻습니다.
    """

    def __init__(
        self,
        *,
        speed: float = 1.0,
        language: str = KOREAN_LANGUAGE,
        speak: Speak | None = None,
        has_voice: HasVoice | None = None,
    ) -> None:
        self._speed = speed
        self._language = language
        self._speak = speak if speak is not None else self._sapi_speak
        self._has_voice = has_voice if has_voice is not None else self._sapi_has_voice
        self._is_injected = speak is not None

    def load(self) -> None:
        """
        쓸 목소리가 있는지 확인합니다. 받을 모델은 없습니다.

        @raises EngineLoadError: Windows가 아니거나 한국어 목소리가 없을 때
        """
        if not self._is_injected and sys.platform != "win32":
            raise EngineLoadError(NOT_WINDOWS)
        try:
            has_voice = self._has_voice()
        except OSError as error:
            raise EngineLoadError(f"Windows 음성을 열지 못했습니다: {error}") from error
        if not has_voice:
            raise EngineLoadError(NO_VOICE)

    def synthesize(self, text: str, speed: float) -> Synthesis:
        """
        문장 하나를 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수(1이 설정한 보통 빠르기)
        @returns: 22kHz, 16비트, 한 채널의 소리
        @raises EngineRunError: 소리를 만들지 못했을 때
        """
        try:
            audio = self._speak(text, sapi_rate(self._speed * speed))
        except OSError as error:
            raise EngineRunError(f"Windows 음성이 문장을 읽지 못했습니다: {error}") from error
        if not audio:
            raise EngineRunError("Windows 음성이 소리를 내주지 않았습니다")
        return Synthesis(audio=audio, sample_rate=SAMPLE_RATE)

    def close(self) -> None:
        """내릴 모델이 없습니다."""

    def _sapi_has_voice(self) -> bool:
        with _com_errors_as_os_errors():
            voice = _create("SAPI.SpVoice")
            return bool(voice.GetVoices(f"Language={self._language}", "").Count)

    def _sapi_speak(self, text: str, rate: int) -> bytes:
        with _com_errors_as_os_errors():
            return self._sapi_speak_unguarded(text, rate)

    def _sapi_speak_unguarded(self, text: str, rate: int) -> bytes:
        voice = _create("SAPI.SpVoice")
        voices = voice.GetVoices(f"Language={self._language}", "")
        if not voices.Count:
            raise EngineRunError(NO_VOICE)
        voice.Voice = voices.Item(0)
        stream = _create("SAPI.SpMemoryStream")
        audio_format = stream.Format
        audio_format.Type = _SAPI_FORMAT_22KHZ_16BIT_MONO
        stream.Format = audio_format
        voice.AudioOutputStream = stream
        voice.Rate = rate
        voice.Speak(text, _SPEAK_IS_NOT_XML)
        return bytes(stream.GetData())


_com_state = threading.local()


@contextlib.contextmanager
def _com_errors_as_os_errors() -> Iterator[None]:
    """
    SAPI가 낸 COM 오류(`comtypes.COMError`, `OSError`가 아님)를 `OSError`로 바꿉니다.

    엔진의 메서드가 그것을 받아 규약의 오류(`EngineLoadError`, `EngineRunError`)로 알립니다.
    """
    try:
        yield
    except (OSError, EngineRunError):
        raise
    except (
        Exception
    ) as error:  # comtypes.COMError는 Windows에서만 가져올 수 있어 이름으로 잡지 않습니다.
        raise OSError(str(error)) from error


def _create(prog_id: str) -> Any:
    """이 스레드에서 COM을 준비하고 SAPI 객체를 만듭니다. 속성은 이름으로 부릅니다(동적 디스패치)."""
    import comtypes
    import comtypes.client

    if not getattr(_com_state, "is_ready", False):
        comtypes.CoInitialize()
        _com_state.is_ready = True
    return comtypes.client.CreateObject(prog_id, dynamic=True)
