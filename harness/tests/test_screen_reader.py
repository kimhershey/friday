"""
@file test_screen_reader.py
@description 화면을 찍은 그림을 시각 모델에 보이고 글로 받는 호출을 대본 엔진으로 확인합니다(VI-01).
@module harness.tests.test_screen_reader
"""

import pytest

from harness.engines.errors import EngineUnavailableError
from harness.engines.input_conversion import convert_messages
from harness.engines.profile import ImageInput, InputKind
from harness.engines.scripted import ScriptedEngine, text_script
from harness.loop.screen_reader import ScreenReader
from harness.messages import ImagePart, Role, TextPart
from harness.tests.support import make_profile

_KEY = "captures/screen/0000.png"
_URL = "data:image/png;base64,AAAA"
_PROMPT = "화면을 읽어 한국어로 전합니다."


def _vision_profile() -> object:
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=896, max_images=2),
    )


def _reader(*scripts: object, profile: object | None = None) -> tuple[ScreenReader, ScriptedEngine]:
    engine = ScriptedEngine(profile or _vision_profile(), list(scripts))  # type: ignore[arg-type]
    return ScreenReader(engine=engine, prompt=_PROMPT, max_tokens=300), engine


async def test_the_picture_goes_before_the_question() -> None:
    reader, engine = _reader(text_script("  디스크 공간이 ", "부족합니다.\n"))

    answer = await reader.read(
        storage_key=_KEY, image_url=_URL, question=" 이 오류 뭐야? ", window="설치 - 오류"
    )

    assert answer == "디스크 공간이 부족합니다."
    request = engine.requests[0]
    system, user = request.messages
    assert (system.role, system.text) == (Role.SYSTEM, _PROMPT)
    assert user.role is Role.USER
    assert user.parts == (
        ImagePart(storage_key=_KEY),
        TextPart(text="[찍은 창] 설치 - 오류\n[질문] 이 오류 뭐야?"),
    )
    assert request.image_urls == {_KEY: _URL}
    assert request.tools == ()
    # 엔진에 넘길 모양으로 바꾸면 그림이 글보다 앞에 옵니다.
    wire = convert_messages(request.messages, engine.profile, request.image_urls)[-1]
    assert [part["type"] for part in wire["content"]] == ["image_url", "text"]


async def test_the_answer_is_short_and_steady() -> None:
    reader, engine = _reader(text_script("메모장입니다."))

    await reader.read(storage_key=_KEY, image_url=_URL, question=None, window=None)

    generation = engine.requests[0].generation
    assert generation.temperature == 0.2
    assert generation.max_tokens == 300


async def test_without_a_question_the_screen_is_described() -> None:
    reader, engine = _reader(text_script("메모장입니다."))

    await reader.read(storage_key=_KEY, image_url=_URL, question="   ", window=None)

    assert engine.requests[0].messages[1].plain_text == (
        "[할 일] 이 화면에 무엇이 보이는지 설명해 주세요."
    )


async def test_an_engine_failure_is_passed_up() -> None:
    reader, _engine = _reader(EngineUnavailableError("추론 서버에 접속하지 못했습니다"))

    with pytest.raises(EngineUnavailableError):
        await reader.read(storage_key=_KEY, image_url=_URL, question=None, window=None)


def test_the_profile_tells_whether_the_model_sees_and_how_large() -> None:
    seeing, _ = _reader()
    blind, _ = _reader(profile=make_profile())

    assert (seeing.can_see, seeing.long_side) == (True, 896)
    assert (blind.can_see, blind.long_side) == (False, 0)
