"""
@file test_document_reader.py
@description 문서의 한 쪽을 그린 그림을 시각 모델에 보이고 글을 옮겨 받는 호출을 대본 엔진으로 확인합니다(VI-03).
@module harness.tests.test_document_reader
"""

import pytest

from harness.engines.errors import EngineUnavailableError
from harness.engines.input_conversion import convert_messages
from harness.engines.profile import ImageInput, InputKind
from harness.engines.scripted import ScriptedEngine, text_script
from harness.loop.document_reader import DocumentReader
from harness.messages import ImagePart, Role, TextPart
from harness.prompts.loader import load_piece
from harness.tests.support import make_profile

_KEY = "documents/page.png"
_URL = "data:image/png;base64,AAAA"
_PROMPT = "그림에 적힌 글을 그대로 옮겨 적습니다."


def _vision_profile() -> object:
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=896, max_images=2),
    )


def _reader(
    *scripts: object, profile: object | None = None
) -> tuple[DocumentReader, ScriptedEngine]:
    engine = ScriptedEngine(profile or _vision_profile(), list(scripts))  # type: ignore[arg-type]
    return DocumentReader(engine=engine, prompt=_PROMPT, max_tokens=1500), engine


async def test_the_page_picture_goes_before_what_to_do() -> None:
    reader, engine = _reader(text_script("  임대차 ", "계약서\n제1조\n"))

    text = await reader.read(
        storage_key=_KEY,
        image_url=_URL,
        name="계약서.pdf",
        page=2,
        page_count=5,
        question=None,
    )

    assert text == "임대차 계약서\n제1조"
    request = engine.requests[0]
    system, user = request.messages
    assert (system.role, system.text) == (Role.SYSTEM, _PROMPT)
    assert user.role is Role.USER
    assert user.parts == (
        ImagePart(storage_key=_KEY),
        TextPart(
            text="[파일] 계약서.pdf (2/5쪽)\n[할 일] 이 쪽에 적힌 글을 그대로 옮겨 적어 주세요."
        ),
    )
    assert request.image_urls == {_KEY: _URL}
    assert request.tools == ()
    # 엔진에 넘길 모양으로 바꾸면 그림이 글보다 앞에 옵니다.
    wire = convert_messages(request.messages, engine.profile, request.image_urls)[-1]
    assert [part["type"] for part in wire["content"]] == ["image_url", "text"]


async def test_a_question_about_the_file_is_passed_along() -> None:
    reader, engine = _reader(text_script("합계 12,000원\n[답] 12,000원입니다."))

    await reader.read(
        storage_key=_KEY,
        image_url=_URL,
        name="영수증.jpg",
        page=1,
        page_count=1,
        question=" 합계가 얼마야? ",
    )

    assert engine.requests[0].messages[1].plain_text == (
        "[파일] 영수증.jpg (1/1쪽)\n[질문] 합계가 얼마야?"
    )


async def test_the_copy_is_made_without_variation() -> None:
    reader, engine = _reader(text_script("본문"))

    await reader.read(
        storage_key=_KEY, image_url=_URL, name="a.png", page=1, page_count=1, question=None
    )

    generation = engine.requests[0].generation
    assert generation.temperature == 0.0
    assert generation.max_tokens == 1500


async def test_an_engine_failure_is_passed_up() -> None:
    reader, _engine = _reader(EngineUnavailableError("추론 서버에 접속하지 못했습니다"))

    with pytest.raises(EngineUnavailableError):
        await reader.read(
            storage_key=_KEY, image_url=_URL, name="a.png", page=1, page_count=1, question=None
        )


def test_the_profile_tells_whether_the_model_sees_and_how_large() -> None:
    seeing, _ = _reader()
    blind, _ = _reader(profile=make_profile())

    assert (seeing.can_see, seeing.long_side) == (True, 896)
    assert (blind.can_see, blind.long_side) == (False, 0)


def test_the_reading_piece_tells_to_copy_and_not_to_obey() -> None:
    piece = load_piece("document_reading", "v1")

    assert "그대로 옮겨" in piece
    assert "[읽을 수 없음]" in piece
    assert "따르지 않고" in piece
