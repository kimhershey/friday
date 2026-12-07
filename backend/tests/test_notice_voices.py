"""
@file test_notice_voices.py
@description 미리 합성한 안내 음성(VR-02) — 안내 문구를 소리로 만들어 Data Storage에 두고, 음성 합성 서버를 쓸 수 없을 때 그 소리로 말하는지 확인합니다.
@module backend.tests.test_notice_voices
"""

import asyncio
import struct
from pathlib import Path

import pytest

from backend.app.ports.speech_engines import SynthesizedSpeech
from backend.app.schemas.voice_status import SpeechOutputStatus
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.notice_voice_service import NoticeVoiceService
from backend.app.services.speech_service import SpeechService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_output_service import SpeechStyle
from backend.tests.voice_fakes import (
    BYTES_PER_CHARACTER,
    SAMPLE_VALUE,
    SYNTHESIS_SAMPLE_RATE,
    FakeSynthesizer,
)
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_NOTICES = ("지금은 답할 수 없어요.", "네, 멈췄어요.")
_RETRY_SECONDS = 0.01


def _samples(audio: bytes) -> set[int]:
    """16비트 소리에 든 표본의 값을 모읍니다."""
    return {value for (value,) in struct.iter_unpack("<h", audio)}


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def synthesizer() -> FakeSynthesizer:
    return FakeSynthesizer()


def _service(storage: LocalFileStorage, synthesizer: FakeSynthesizer) -> NoticeVoiceService:
    return NoticeVoiceService(
        storage=storage, synthesizer=synthesizer, texts=_NOTICES, retry_seconds=_RETRY_SECONDS
    )


# ── 미리 만들기 ───────────────────────────────────────────


async def test_every_notice_is_made_once_and_kept(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    service = _service(storage, synthesizer)

    assert await service.prepare() is True
    assert await service.prepare() is True

    # 문구마다 한 번만 합성하고, 보통 속도로 만듭니다.
    assert synthesizer.texts == list(_NOTICES)
    assert synthesizer.speeds == [1.0, 1.0]
    stored = await storage.list_objects("speech")
    assert len(stored) == len(_NOTICES)
    # 저장 키에는 문구의 글이 들어가지 않습니다.
    assert all(item.key.name.startswith("notices/default/") for item in stored)


async def test_a_restarted_backend_reads_what_was_made_before(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    await _service(storage, synthesizer).prepare()
    restarted = _service(storage, FakeSynthesizer())

    found = await restarted.find(_NOTICES[0])

    assert found is not None
    assert found.sample_rate == SYNTHESIS_SAMPLE_RATE
    assert len(found.audio) == len(_NOTICES[0]) * BYTES_PER_CHARACTER
    assert _samples(found.audio) == {SAMPLE_VALUE}


async def test_only_the_fixed_notices_are_found(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    service = _service(storage, synthesizer)

    # 만들기 전에는 없고, 정해 둔 안내가 아닌 글은 만들어도 없습니다.
    assert await service.find(_NOTICES[0]) is None
    await service.prepare()
    assert await service.find("오늘 날씨는 맑아요.") is None


async def test_preparing_goes_on_once_the_server_answers(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    synthesizer.failures_left = 3
    service = _service(storage, synthesizer)

    # 합성 서버가 아직 답하지 않으면 남겨 두고, 뒤에서 간격을 두고 다시 해 봅니다.
    assert await service.prepare() is False
    service.start()
    async with asyncio.timeout(5):
        while await service.find(_NOTICES[-1]) is None:
            await asyncio.sleep(_RETRY_SECONDS)
    await service.aclose()

    assert len(await storage.list_objects("speech")) == len(_NOTICES)


async def test_a_new_reference_voice_gets_new_notices(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    await _service(storage, synthesizer).prepare()
    await storage.write_bytes(StorageKey(kind="speech", name="reference/voice.wav"), b"RIFF")

    changed = _service(storage, synthesizer)
    # 앞선 목소리로 만든 소리는 쓰지 않고, 새 목소리로 다시 만듭니다.
    assert await changed.find(_NOTICES[0]) is None
    await changed.prepare()

    assert synthesizer.texts == [*_NOTICES, *_NOTICES]
    assert await changed.find(_NOTICES[0]) is not None


async def test_a_file_of_another_shape_is_not_played(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    await _service(storage, synthesizer).prepare()
    for item in await storage.list_objects("speech"):
        await storage.write_bytes(item.key, b"not a wav file")

    assert await _service(storage, synthesizer).find(_NOTICES[0]) is None


# ── 말하기에 닿는지 ─────────────────────────────────────────


async def test_a_prepared_notice_is_spoken_while_the_server_is_down(
    storage: LocalFileStorage, synthesizer: FakeSynthesizer
) -> None:
    notices = _service(storage, synthesizer)
    await notices.prepare()
    stream = StatusStreamService()
    speech_service = SpeechService(
        host=HostConnectionService(heartbeat_seconds=30),
        voice=None,  # type: ignore[arg-type]  # 합성만 보므로 음성 세션은 쓰지 않습니다.
        stream=stream,
        synthesizer=synthesizer,
        playback_margin_seconds=0,
        style=lambda: SpeechStyle(speed=1.0, gain=0.5),
        notice_voices=notices,
    )
    synthesizer.failures_left = 99

    notice = await speech_service.synthesize(_NOTICES[0])
    answer = await speech_service.synthesize("오늘 날씨는 맑아요.")

    # 정해 둔 안내는 미리 만든 소리로, 지금의 음량에 맞춰 나갑니다.
    assert isinstance(notice, SynthesizedSpeech)
    assert _samples(notice.audio) == {SAMPLE_VALUE // 2}
    # 그 밖의 문장은 만들 수 없으므로 안내음과 화면 표시로 넘어갑니다(VR-18).
    assert answer is None
    assert speech_service.output == SpeechOutputStatus(is_failing=True)
