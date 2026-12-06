"""
@file test_document_tools.py
@description 문서 읽기 도구(SVC-BLT-08)의 등급, 호스트 에이전트에 보내는 명령, 글 층과 그림의 갈림, 한도, 결과의 글을 확인합니다(VI-03).
@module backend.tests.test_document_tools

테스트가 호스트 에이전트와 시각 모델 노릇을 합니다. 실제 파일은 읽지 않습니다.
"""

import asyncio
import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from backend.app.core.app import create_app
from backend.app.services.document_service import DocumentService, file_name
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.slot_runtime_service import SlotEmptyError
from backend.app.tools.base import ToolContext, ToolError, ToolOutput
from backend.app.tools.document_tools import ReadDocumentTool
from backend.tests.conftest import build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from harness.engines.errors import EngineUnavailableError
from harness.engines.profile import ImageInput, InputKind, ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.document_reader import DocumentReader
from harness.tests.support import make_profile
from shared.config.settings import DocumentSettings
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.host_document import (
    COMMAND_DOCUMENT_RENDER,
    DocumentKind,
    DocumentRenderData,
)
from shared.protocol.host_screen import pack_image

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=datetime(2026, 12, 6, 9, 0, tzinfo=UTC),
)
_PDF = "C:\\Users\\me\\Documents\\계약서.pdf"
_PHOTO = "C:\\Users\\me\\Pictures\\영수증.jpg"
_PNG = b"\x89PNG\r\n\x1a\n" + b"page-picture"
_BODY = "임대차 계약서 제1조 임대인은 다음 부동산을 임차인에게 임대한다. 보증금은 일금 오천만 원으로 한다."

type _Reply = DocumentRenderData | str


def _text_page(page: int, page_count: int, text: str = _BODY) -> DocumentRenderData:
    """글 층이 충분해 그림이 실리지 않은 쪽."""
    return DocumentRenderData(
        path=_PDF, kind=DocumentKind.PDF, page=page, page_count=page_count, text=text
    )


def _picture_page(
    page: int, page_count: int, *, path: str = _PDF, text: str = ""
) -> DocumentRenderData:
    """글이 그림으로만 들어 그림이 실린 쪽."""
    kind = DocumentKind.PDF if path == _PDF else DocumentKind.IMAGE
    return DocumentRenderData(
        path=path,
        kind=kind,
        page=page,
        page_count=page_count,
        text=text,
        image=pack_image(_PNG),
        image_width=1200,
        image_height=1600,
    )


def _seeing_profile(long_side: int = 896) -> ModelProfile:
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=long_side, max_images=2),
    )


class _Runtime:
    """자리의 실행 구성 가운데 문서 서비스가 보는 것만 가진 가짜."""

    def __init__(self, reader: DocumentReader) -> None:
        self.document_reader = reader
        self.model_name = "시험 모델"


class _Slots:
    """정해 둔 실행 구성을 내주는 가짜 자리 서비스."""

    def __init__(self, engine: ScriptedEngine | None) -> None:
        self.engine = engine
        self.asked: list[str] = []
        self.failure: Exception | None = None

    async def get(self, slot: str) -> _Runtime:
        self.asked.append(slot)
        if self.failure is not None:
            raise self.failure
        if self.engine is None:
            raise SlotEmptyError(slot)
        reader = DocumentReader(engine=self.engine, prompt="글을 옮겨 적습니다.", max_tokens=900)
        return _Runtime(reader)


class _Clock:
    """손으로 돌리는 시계."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _Kit:
    """문서 서비스와 도구, 그리고 그것이 기대는 가짜들."""

    def __init__(
        self,
        control: HostControlService,
        *scripts: Script,
        profile: ModelProfile | None = None,
        has_model: bool = True,
        settings: DocumentSettings | None = None,
    ) -> None:
        self.engine = ScriptedEngine(profile or _seeing_profile(), list(scripts))
        self.slots = _Slots(self.engine if has_model else None)
        self.clock = _Clock()
        self.settings = settings or DocumentSettings(_env_file=None)
        self.service = DocumentService(
            host=control,
            slots=self.slots,  # type: ignore[arg-type]
            settings=self.settings,
            clock=self.clock,
        )
        self.tool = ReadDocumentTool(
            documents=self.service, timeout_seconds=self.settings.timeout_seconds
        )


@pytest.fixture
def host() -> HostConnectionService:
    return HostConnectionService(heartbeat_seconds=30)


@pytest.fixture
def control(host: HostConnectionService) -> HostControlService:
    return HostControlService(host=host)


@pytest.fixture
async def agent(host: HostConnectionService) -> AsyncIterator[FakeAgentLink]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    yield link
    link.disconnect()
    await serving


async def _answer(agent: FakeAgentLink, reply: _Reply) -> dict[str, Any]:
    """호스트 에이전트가 요청 하나를 받아 정해 둔 답을 보냅니다. 글이면 하지 못한 까닭으로 보냅니다."""
    request = await agent.receive()
    if isinstance(reply, str):
        result = ControlResult(ok=False, error_code=ControlErrorCode.FAILED, error_detail=reply)
    else:
        result = ControlResult(ok=True, data=reply.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, result, reply_to=request.id)
    payload: dict[str, Any] = request.payload
    return payload


async def _read(
    kit: _Kit, agent: FakeAgentLink, arguments: dict[str, Any], *replies: _Reply
) -> tuple[list[dict[str, Any]], ToolOutput]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 요청들과 도구가 낸 결과를 돌려줍니다."""
    running = asyncio.create_task(kit.tool.run(arguments, _CONTEXT))
    payloads = [await _answer(agent, reply) for reply in replies]
    return payloads, await running


async def _refused(
    kit: _Kit, agent: FakeAgentLink, arguments: dict[str, Any], *replies: _Reply
) -> str:
    """도구가 하지 못했다고 돌려주는 글을 받습니다."""
    with pytest.raises(ToolError) as caught:
        await _read(kit, agent, arguments, *replies)
    return str(caught.value)


# ── 등록 항목 ─────────────────────────────────────────────


def test_reading_is_free_and_its_result_counts_as_outside_content(
    control: HostControlService,
) -> None:
    spec = _Kit(control).tool.spec

    assert (spec.name, spec.base_grade, spec.group) == (
        "read_document",
        PermissionGrade.READ,
        ToolGroup.FILES,
    )
    assert spec.location is ExecutionLocation.HOST_AGENT
    # 파일에 적힌 글은 밖에서 온 것일 수 있어, 읽은 뒤의 동작은 승인을 받게 됩니다.
    assert spec.reads_external
    # 문서의 내용은 학습 데이터로 모으지 않습니다.
    assert spec.sensitive
    assert not spec.unattended_allowed
    assert spec.timeout_seconds == 300.0
    assert spec.parameters["required"] == ["path"]


def test_the_tool_is_registered_before_the_screen_tools() -> None:
    registry = create_app(build_test_settings()).state.tool_registry

    names = [tool.spec.name for tool in registry.all()]

    assert names[-3:] == ["read_document", "look_at_screen", "operate_screen"]


# ── 글 층이 있는 PDF ──────────────────────────────────────


async def test_pages_with_text_are_read_without_the_model(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control)

    payloads, output = await _read(
        kit,
        agent,
        {"path": " ~/Documents/계약서.pdf "},
        _text_page(1, 2, "첫 쪽의 글"),
        _text_page(2, 2, "둘째 쪽의 글"),
    )

    assert [payload["command"] for payload in payloads] == [COMMAND_DOCUMENT_RENDER] * 2
    assert payloads[0]["arguments"] == {
        "path": "~/Documents/계약서.pdf",
        "page": 1,
        # 모델 프로필이 권하는 크기로 그리게 합니다.
        "max_long_side": 896,
        "skip_image_text_characters": 40,
    }
    assert payloads[1]["arguments"]["page"] == 2
    assert payloads[0]["timeout_seconds"] == 30.0
    assert output.text == (
        "[파일에서 읽은 내용: 계약서.pdf] 전체 2쪽\n── 1쪽 ──\n첫 쪽의 글\n── 2쪽 ──\n둘째 쪽의 글"
    )
    assert output.summary == "계약서.pdf 2쪽을 모두 읽음"
    assert kit.engine.requests == []


async def test_text_pages_are_read_even_without_a_model(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, has_model=False)

    payloads, output = await _read(kit, agent, {"path": _PDF}, _text_page(1, 1))

    # 모델이 없으면 설정의 기본 크기로 그리게 합니다.
    assert payloads[0]["arguments"]["max_long_side"] == 1600
    assert _BODY in output.text


# ── 글이 그림으로만 든 쪽 ─────────────────────────────────


async def test_a_scanned_page_is_shown_to_the_model(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, text_script("합계 12,000원\n[답] 12,000원입니다."))

    _payloads, output = await _read(
        kit,
        agent,
        {"path": _PHOTO, "question": " 합계가 얼마야? "},
        _picture_page(1, 1, path=_PHOTO),
    )

    request = kit.engine.requests[0]
    assert kit.slots.asked == ["chat_main"]
    assert request.messages[1].plain_text == "[파일] 영수증.jpg (1/1쪽)\n[질문] 합계가 얼마야?"
    # 그림은 저장하지 않고 데이터 주소로만 넘깁니다.
    assert list(request.image_urls.values()) == [
        "data:image/png;base64," + base64.b64encode(_PNG).decode("ascii")
    ]
    assert output.text == (
        "[파일에서 읽은 내용: 영수증.jpg] 전체 1쪽\n"
        "── 1쪽 (그림에서 옮겨 적음) ──\n"
        "합계 12,000원\n[답] 12,000원입니다.\n"
        "[안내] '그림에서 옮겨 적음'이라고 적힌 쪽은 모델이 그림을 보고 적은 것이라 틀린 글자가 있을 수 있습니다. "
        "금액, 날짜, 이름, 번호처럼 중요한 값은 원본을 확인해 달라고 사용자에게 알립니다."
    )
    assert output.summary == "영수증.jpg 1쪽을 모두 읽음"


async def test_text_pages_and_scanned_pages_are_told_apart(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, text_script("도장이 찍힌 서명란"))

    _payloads, output = await _read(
        kit,
        agent,
        {"path": _PDF},
        _text_page(1, 2, "본문"),
        # 글 층이 조금 있어도 그림이 실렸으면 그림을 읽습니다.
        _picture_page(2, 2, text="3"),
    )

    assert "── 1쪽 ──\n본문\n── 2쪽 (그림에서 옮겨 적음) ──\n도장이 찍힌 서명란" in output.text
    assert len(kit.engine.requests) == 1


async def test_a_page_the_model_found_nothing_on_is_said_to_be_empty(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, text_script("   "))

    _payloads, output = await _read(kit, agent, {"path": _PDF}, _picture_page(1, 1))

    assert "── 1쪽 (그림에서 옮겨 적음) ──\n(글이 없습니다)" in output.text


async def test_a_scanned_page_needs_a_model_that_sees(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    without_model = _Kit(control, has_model=False)
    blind = _Kit(control, profile=make_profile())
    unknown = _Kit(control)
    unknown.slots.failure = RuntimeError("DB에 닿지 못함")

    no_model = await _refused(without_model, agent, {"path": _PDF}, _picture_page(1, 3))
    cannot_see = await _refused(blind, agent, {"path": _PDF}, _picture_page(1, 3))
    not_known = await _refused(unknown, agent, {"path": _PDF}, _picture_page(1, 3))

    assert "그림을 읽을 모델이 꽂혀 있지 않습니다" in no_model
    assert "지금 꽂힌 모델(시험 모델)은 그림을 받지 못합니다" in cannot_see
    assert "모델의 배정을 읽지 못해" in not_known
    assert blind.engine.requests == []


async def test_a_blind_model_still_gets_the_little_text_a_page_holds(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, profile=make_profile())

    _payloads, output = await _read(kit, agent, {"path": _PDF}, _picture_page(1, 1, text="표지"))

    assert "── 1쪽 ──\n표지" in output.text
    assert "[안내]" not in output.text


async def test_a_model_failure_on_the_first_page_is_reported(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, EngineUnavailableError("추론 서버에 접속하지 못했습니다"))

    detail = await _refused(kit, agent, {"path": _PDF}, _picture_page(1, 2))

    assert detail == "쪽의 그림을 꺼냈지만 모델이 읽어 주지 못했습니다."


# ── 한도와 이어 읽기 ──────────────────────────────────────


async def test_only_so_many_pages_are_read_at_once(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, settings=DocumentSettings(pages_per_call=2, _env_file=None))

    payloads, output = await _read(
        kit, agent, {"path": _PDF}, _text_page(1, 9, "하나"), _text_page(2, 9, "둘")
    )

    assert len(payloads) == 2
    assert output.text.splitlines()[0] == "[파일에서 읽은 내용: 계약서.pdf] 전체 9쪽 가운데 1~2쪽"
    assert output.text.splitlines()[-1] == "[더 있음] 3쪽부터는 first_page=3로 다시 불러 읽습니다."
    assert output.summary == "계약서.pdf 1~2쪽을 읽음(전체 9쪽)"


async def test_reading_goes_on_from_the_asked_page(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control)

    payloads, output = await _read(
        kit, agent, {"path": _PDF, "first_page": 9}, _text_page(9, 9, "마지막 쪽")
    )

    assert payloads[0]["arguments"]["page"] == 9
    assert (
        output.text == "[파일에서 읽은 내용: 계약서.pdf] 전체 9쪽 가운데 9쪽\n── 9쪽 ──\n마지막 쪽"
    )


async def test_long_text_is_cut_at_the_limit(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, settings=DocumentSettings(max_characters=1000, _env_file=None))

    payloads, output = await _read(
        kit, agent, {"path": _PDF}, _text_page(1, 5, "x" * 700), _text_page(2, 5, "y" * 700)
    )

    assert len(payloads) == 2
    assert output.text.count("x") == 700
    assert output.text.count("y") == 300
    assert "(이 쪽은 길어서 여기까지만 실었습니다)" in output.text
    assert "[더 있음] 3쪽부터는" in output.text


async def test_no_new_page_is_started_when_half_the_time_is_gone(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control, settings=DocumentSettings(timeout_seconds=100, _env_file=None))
    running = asyncio.create_task(kit.tool.run({"path": _PDF}, _CONTEXT))

    # 첫 쪽을 꺼내는 사이에 시간이 절반 넘게 흘렀습니다.
    request = await agent.receive()
    kit.clock.now = 60.0
    result = ControlResult(ok=True, data=_text_page(1, 5, "첫 쪽").model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, result, reply_to=request.id)
    output = await running

    assert "전체 5쪽 가운데 1쪽" in output.text
    assert "[더 있음] 2쪽부터는" in output.text
    assert output.summary == "계약서.pdf 1쪽을 읽음(전체 5쪽)"


async def test_a_failure_on_a_later_page_keeps_what_was_read(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control)

    _payloads, output = await _read(
        kit, agent, {"path": _PDF}, _text_page(1, 3, "첫 쪽"), "파일이 깨졌습니다."
    )

    assert "── 1쪽 ──\n첫 쪽" in output.text
    assert output.text.splitlines()[-1] == (
        "[멈춤] 2쪽은 읽지 못했습니다. 파일을 읽지 못했습니다. 파일이 깨졌습니다."
    )


# ── 하지 못할 때 ──────────────────────────────────────────


async def test_what_the_agent_could_not_do_is_passed_on(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    kit = _Kit(control)

    detail = await _refused(
        kit, agent, {"path": _PDF, "first_page": 7}, "이 파일은 3쪽까지 있습니다. 7쪽은 없습니다."
    )

    assert detail == "파일을 읽지 못했습니다. 이 파일은 3쪽까지 있습니다. 7쪽은 없습니다."


async def test_without_the_host_agent_nothing_is_read(control: HostControlService) -> None:
    kit = _Kit(control)

    with pytest.raises(ToolError, match="파일을 읽지 못했습니다"):
        await kit.tool.run({"path": _PDF}, _CONTEXT)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({}, "경로"),
        ({"path": "   "}, "경로"),
        ({"path": _PDF, "first_page": 0}, "first_page"),
        ({"path": _PDF, "first_page": "2"}, "first_page"),
        ({"path": _PDF, "first_page": True}, "first_page"),
    ],
)
async def test_bad_arguments_are_refused_before_asking_the_agent(
    control: HostControlService, arguments: dict[str, Any], expected: str
) -> None:
    kit = _Kit(control)

    with pytest.raises(ToolError, match=expected):
        await kit.tool.run(arguments, _CONTEXT)

    assert kit.slots.asked == []


def test_the_file_name_is_taken_from_either_kind_of_path() -> None:
    assert file_name("C:\\Users\\me\\문서\\계약서.pdf") == "계약서.pdf"
    assert file_name("/home/me/문서/계약서.pdf") == "계약서.pdf"
