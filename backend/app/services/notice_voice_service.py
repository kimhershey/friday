"""
@file notice_voice_service.py
@description service 계층(SVC-VOICE-03) — 정해 둔 안내 문구를 미리 소리로 만들어 Data Storage에 두고, 음성 합성 서버를 쓸 수 없을 때 그 소리를 내줍니다(VR-02).
@module backend.app.services.notice_voice_service

최소 모드처럼 음성 합성 서버가 내려가 있거나 모드를 바꾸는 중에도 "지금은 답할 수 없습니다" 같은
상태 안내는 소리로 나가야 합니다. 백엔드가 뜨면 뒤에서 안내 문구를 하나씩 합성해 저장하고,
합성 서버에 닿지 못하면 간격을 두고 다시 해 봅니다. 저장 키는 기준 음성의 꼬리표와 문구의
해시로 정하므로, 기준 음성을 바꾸면 새 목소리로 다시 만듭니다.
"""

import asyncio
import hashlib
import io
import logging
import wave
from collections.abc import Sequence

from backend.app.ports.speech_engines import (
    SpeechEngineError,
    SpeechSynthesizer,
    SynthesizedSpeech,
)
from shared.ports.data_storage import DataStorage, StorageObjectNotFoundError
from shared.storage.keys import StorageKey

logger = logging.getLogger(__name__)

_KIND = "speech"
_FOLDER = "notices"
# 기준 음성의 저장 키. 음성 합성 서버가 읽는 파일과 같습니다.
_REFERENCE_VOICE_KEY = StorageKey(kind=_KIND, name="reference/voice.wav")
# 기준 음성이 없을 때(엔진의 기본 목소리)의 꼬리표.
_DEFAULT_VOICE_TAG = "default"
_SAMPLE_BYTES = 2
_CHANNELS = 1


def _text_name(text: str) -> str:
    """문구의 파일 이름을 만듭니다. 글 자체는 이름에 넣지 않습니다."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _encode_wav(speech: SynthesizedSpeech) -> bytes:
    """만든 소리를 표본 주파수가 함께 적히는 WAV로 적습니다."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(_CHANNELS)
        writer.setsampwidth(_SAMPLE_BYTES)
        writer.setframerate(speech.sample_rate)
        writer.writeframes(speech.audio)
    return buffer.getvalue()


def _decode_wav(data: bytes) -> SynthesizedSpeech | None:
    """저장해 둔 WAV를 읽습니다. 모양이 다르면(다른 프로그램이 쓴 파일) None을 줍니다."""
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            is_expected = (
                reader.getnchannels() == _CHANNELS and reader.getsampwidth() == _SAMPLE_BYTES
            )
            if not is_expected:
                return None
            audio = reader.readframes(reader.getnframes())
            sample_rate = reader.getframerate()
    except (wave.Error, EOFError):
        return None
    if not audio:
        return None
    return SynthesizedSpeech(audio=audio, sample_rate=sample_rate)


class NoticeVoiceService:
    """미리 합성한 안내 음성의 서비스."""

    def __init__(
        self,
        *,
        storage: DataStorage,
        synthesizer: SpeechSynthesizer,
        texts: Sequence[str],
        retry_seconds: float,
    ) -> None:
        """
        @param storage: Data Storage 어댑터
        @param synthesizer: 음성 합성 어댑터
        @param texts: 미리 만들어 둘 안내 문구
        @param retry_seconds: 합성 서버에 닿지 못했을 때 다시 해 보는 간격(초)
        """
        self._storage = storage
        self._synthesizer = synthesizer
        self._texts = tuple(dict.fromkeys(texts))
        self._retry_seconds = retry_seconds
        # 읽어 둔 소리. 합성이 안 되는 급한 때에 저장소를 다시 읽지 않습니다.
        self._loaded: dict[str, SynthesizedSpeech] = {}
        self._voice_tag: str | None = None
        self._task: asyncio.Task[None] | None = None

    # ── 미리 만들기 ───────────────────────────────────────────

    def start(self) -> None:
        """뒤에서 안내 음성을 만들기 시작합니다. 백엔드가 뜰 때 한 번 부릅니다."""
        if self._task is None:
            self._task = asyncio.create_task(self._keep_preparing())

    async def aclose(self) -> None:
        """만드는 일을 그칩니다."""
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def prepare(self) -> bool:
        """
        아직 없는 안내 음성을 만들어 저장합니다.

        @returns: 모든 문구의 소리가 저장되어 있으면 True. 합성 서버에 닿지 못해 남았으면 False
        """
        voice_tag = await self._read_voice_tag()
        for text in self._texts:
            key = self._key(voice_tag, text)
            if await self._storage.stat(key) is not None:
                continue
            try:
                speech = await self._synthesizer.synthesize(text)
            except SpeechEngineError:
                # 합성 서버가 아직 안 떴거나 내려가 있습니다. 나머지는 다음에 만듭니다.
                return False
            await self._storage.write_bytes(key, _encode_wav(speech))
            self._loaded[text] = speech
        return True

    async def _keep_preparing(self) -> None:
        """모든 안내 음성이 저장될 때까지 간격을 두고 다시 해 봅니다."""
        while True:
            try:
                if await self.prepare():
                    logger.info("안내 음성 %d개를 미리 만들어 두었습니다", len(self._texts))
                    return
            except OSError:
                logger.warning("안내 음성을 저장하지 못했습니다. 잠시 뒤에 다시 해 봅니다")
            await asyncio.sleep(self._retry_seconds)

    # ── 꺼내 쓰기 ────────────────────────────────────────────

    async def find(self, text: str) -> SynthesizedSpeech | None:
        """
        문구의 미리 만든 소리를 찾습니다.

        @param text: 소리 내어 읽을 글
        @returns: 미리 만든 소리. 정해 둔 안내가 아니거나 아직 만들지 못했으면 None
        """
        if text not in self._texts:
            return None
        loaded = self._loaded.get(text)
        if loaded is not None:
            return loaded

        # 앞선 실행에서 만들어 둔 소리를 저장소에서 읽습니다.
        try:
            voice_tag = await self._read_voice_tag()
            data = await self._storage.read_bytes(self._key(voice_tag, text))
        except (StorageObjectNotFoundError, OSError):
            return None
        speech = _decode_wav(data)
        if speech is not None:
            self._loaded[text] = speech
        return speech

    # ── 저장 키 ──────────────────────────────────────────────

    async def _read_voice_tag(self) -> str:
        """기준 음성의 꼬리표를 정합니다. 기준 음성이 바뀌면 꼬리표도 바뀝니다."""
        if self._voice_tag is not None:
            return self._voice_tag
        reference = await self._storage.stat(_REFERENCE_VOICE_KEY)
        if reference is None:
            self._voice_tag = _DEFAULT_VOICE_TAG
        else:
            stamp = f"{reference.size_bytes}:{reference.modified_at.isoformat()}"
            self._voice_tag = hashlib.sha256(stamp.encode("utf-8")).hexdigest()[:12]
        return self._voice_tag

    def _key(self, voice_tag: str, text: str) -> StorageKey:
        """문구 하나의 저장 키를 만듭니다."""
        return StorageKey(kind=_KIND, name=f"{_FOLDER}/{voice_tag}/{_text_name(text)}.wav")
