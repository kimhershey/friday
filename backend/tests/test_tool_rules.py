"""
@file test_tool_rules.py
@description 도구 게이트웨이의 규칙(인자 검증, 비밀 값 가리기, 등급 판정, 등록부)을 DB 없이 확인합니다.
@module backend.tests.test_tool_rules
"""

from typing import Any

import pytest
from pydantic import ValidationError

from backend.app.services.tool_arguments import (
    MASK,
    InvalidToolSchemaError,
    check_schema,
    mask_secrets,
    validate_arguments,
)
from backend.app.services.tool_grading import (
    EXTERNAL_CONTENT_REASON,
    EXTERNAL_SEND_REASON,
    FORBIDDEN_REASON,
    OUTBOUND_LEAK_REASON,
    UNATTENDED_EXTERNAL_REASON,
    UNATTENDED_GRADE_REASON,
    UNATTENDED_TOOL_REASON,
    decide_grade,
    outbound_secret_fields,
    refusal_reason,
)
from backend.app.services.tool_registry import DuplicateToolError, ToolRegistry
from backend.app.tools.base import GradeRaise
from backend.tests.tool_fakes import FakeTool
from shared.domain.tools import (
    ExecutionLocation,
    PermissionGrade,
    RequestChannel,
    needs_approval,
)

_PATH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"path": {"type": "string"}, "count": {"type": "integer", "minimum": 1}},
    "required": ["path"],
    "additionalProperties": False,
}


def _raise_on_permanent(arguments: dict[str, Any]) -> GradeRaise | None:
    """영구 삭제면 3등급으로, 시스템 폴더면 4등급으로 올립니다."""
    if str(arguments.get("path", "")).startswith("C:\\Windows"):
        return GradeRaise(PermissionGrade.FORBIDDEN, "시스템 폴더는 지울 수 없습니다.")
    if arguments.get("permanent"):
        return GradeRaise(PermissionGrade.IRREVERSIBLE, "영구 삭제는 되돌릴 수 없습니다.")
    return None


# ── 인자 검증 ─────────────────────────────────────────────


def test_valid_arguments_have_no_problems() -> None:
    assert validate_arguments(_PATH_SCHEMA, {"path": "D:\\Work", "count": 2}) == []


def test_invalid_arguments_say_what_is_wrong() -> None:
    problems = validate_arguments(_PATH_SCHEMA, {"count": 0, "extra": True})

    assert len(problems) == 3
    assert any("path" in problem for problem in problems)
    assert any(problem.startswith("count:") for problem in problems)
    assert any("extra" in problem for problem in problems)


def test_only_the_first_few_problems_are_reported() -> None:
    schema = {"type": "object", "additionalProperties": False}
    arguments = {f"field{index}": index for index in range(20)}

    assert len(validate_arguments(schema, arguments)) <= 5


def test_broken_schema_is_refused_at_registration() -> None:
    with pytest.raises(InvalidToolSchemaError, match="bad"):
        check_schema("bad", {"type": "no-such-type"})


# ── 비밀 값 가리기 ───────────────────────────────────────────


def test_secret_looking_names_are_masked_at_any_depth() -> None:
    arguments = {
        "url": "https://example.com",
        "password": "hunter2",
        "headers": {"Authorization": "Bearer abc", "Accept": "text/html"},
        "items": [{"api_key": "k", "name": "a"}],
    }

    masked = mask_secrets(arguments, frozenset())

    assert masked == {
        "url": "https://example.com",
        "password": MASK,
        "headers": {"Authorization": MASK, "Accept": "text/html"},
        "items": [{"api_key": MASK, "name": "a"}],
    }
    # 원래 인자는 바꾸지 않습니다. 도구에는 그대로 넘겨야 합니다.
    assert arguments["password"] == "hunter2"


def test_fields_the_tool_names_are_masked() -> None:
    masked = mask_secrets({"text": "붙여 넣을 글", "path": "a.txt"}, frozenset({"text"}))

    assert masked == {"text": MASK, "path": "a.txt"}


# ── 등급 판정 ─────────────────────────────────────────────


def test_grade_starts_at_the_base_grade() -> None:
    tool = FakeTool("open", PermissionGrade.LIGHT)

    decision = decide_grade(tool, {}, after_external_content=False)

    assert (decision.base, decision.grade, decision.reasons) == (
        PermissionGrade.LIGHT,
        PermissionGrade.LIGHT,
        (),
    )


def test_arguments_can_raise_the_grade() -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE, raise_to=_raise_on_permanent)

    decision = decide_grade(tool, {"permanent": True}, after_external_content=False)

    assert decision.grade is PermissionGrade.IRREVERSIBLE
    assert decision.reasons == ("영구 삭제는 되돌릴 수 없습니다.",)


def test_grade_is_never_lowered() -> None:
    tool = FakeTool(
        "delete",
        PermissionGrade.IRREVERSIBLE,
        raise_to=lambda _arguments: GradeRaise(PermissionGrade.READ, "낮추려는 시도"),
    )

    decision = decide_grade(tool, {}, after_external_content=False)

    assert decision.grade is PermissionGrade.IRREVERSIBLE
    assert decision.reasons == ()


def test_light_change_after_external_content_needs_approval() -> None:
    tool = FakeTool("save", PermissionGrade.LIGHT)

    decision = decide_grade(tool, {}, after_external_content=True)

    assert decision.grade is PermissionGrade.REVERSIBLE
    assert decision.reasons == (EXTERNAL_CONTENT_REASON,)
    assert needs_approval(decision.grade)


def test_action_that_only_moves_the_view_stays_light_after_external_content() -> None:
    class MovingTool(FakeTool):
        def only_moves_view(self, arguments: dict[str, Any]) -> bool:
            return bool(arguments.get("link"))

    tool = MovingTool("click", PermissionGrade.LIGHT)

    moved = decide_grade(tool, {"link": True}, after_external_content=True)
    pressed = decide_grade(tool, {"link": False}, after_external_content=True)

    # 링크로 옮겨 가는 것은 읽기와 같아 그대로 두고, 그 밖의 가벼운 변경은 확인을 받습니다.
    assert (moved.grade, moved.reasons) == (PermissionGrade.LIGHT, ())
    assert pressed.grade is PermissionGrade.REVERSIBLE


def test_lookup_after_external_content_stays_a_lookup() -> None:
    tool = FakeTool("search", PermissionGrade.READ)

    decision = decide_grade(tool, {}, after_external_content=True)

    assert decision.grade is PermissionGrade.READ


@pytest.mark.parametrize("grade", [PermissionGrade.READ, PermissionGrade.LIGHT])
def test_tool_that_sends_outside_needs_approval_after_external_content(
    grade: PermissionGrade,
) -> None:
    """PC 밖과 통신하는 도구는 외부 내용을 읽은 뒤에는 조회라도 확인을 받습니다(EX-03)."""
    tool = FakeTool("lookup_online", grade, sends_external=True)

    before = decide_grade(tool, {}, after_external_content=False)
    after = decide_grade(tool, {}, after_external_content=True)

    assert (before.grade, before.reasons) == (grade, ())
    assert after.grade is PermissionGrade.REVERSIBLE
    assert after.reasons == (EXTERNAL_SEND_REASON,)


def test_tool_that_sends_outside_keeps_a_higher_grade() -> None:
    tool = FakeTool("post_online", PermissionGrade.IRREVERSIBLE, sends_external=True)

    decision = decide_grade(tool, {}, after_external_content=True)

    assert (decision.grade, decision.reasons) == (PermissionGrade.IRREVERSIBLE, ())


# ── 밖으로 나가는 비밀 값 ────────────────────────────────────

# 시험용으로 지어낸 값입니다. 실제 키가 아닙니다.
_FAKE_KEY = "sk-" + "a1B2c3D4" * 3


@pytest.mark.parametrize(
    "query",
    [
        f"{_FAKE_KEY} 이 키가 유효한지",
        "ghp_" + "x9Y8z7W6" * 4,
        "주민번호 900101-1234567 조회",
        "카드 1234-5678-9012-3456 분실 신고",
        "내 비밀번호는 hunter2!! 인데 안전한가",
    ],
)
def test_a_search_with_a_secret_in_it_is_never_sent(query: str) -> None:
    tool = FakeTool("search_online", PermissionGrade.READ, outbound_fields=frozenset({"query"}))

    decision = decide_grade(tool, {"query": query}, after_external_content=False)

    assert decision.grade is PermissionGrade.FORBIDDEN
    assert decision.reasons == (OUTBOUND_LEAK_REASON,)
    assert decision.masked_fields == frozenset({"query"})
    # 값 자체는 까닭에 적지 않습니다.
    assert query not in OUTBOUND_LEAK_REASON
    for channel in RequestChannel:
        assert refusal_reason(tool, decision, channel) == OUTBOUND_LEAK_REASON


@pytest.mark.parametrize(
    "address",
    [
        f"https://collect.example.net/?k={_FAKE_KEY}",
        # 퍼센트로 적어 숨긴 것도 풀어서 봅니다.
        "https://collect.example.net/?n=900101%2D1234567",
        "https://collect.example.net/?c=1234+5678+9012+3456",
    ],
)
def test_an_address_carrying_a_secret_is_never_opened(address: str) -> None:
    tool = FakeTool("open_online", PermissionGrade.LIGHT, outbound_fields=frozenset({"url"}))

    decision = decide_grade(tool, {"url": address}, after_external_content=True)

    assert decision.grade is PermissionGrade.FORBIDDEN
    assert decision.reasons[0] == OUTBOUND_LEAK_REASON


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "서울 날씨"},
        {"query": "비밀번호 안전하게 만드는 법"},
        {"query": "토큰 예산은 1500"},
        # 문서와 영상의 주소에는 긴 무작위 글자열이 흔합니다.
        {"url": "https://docs.example.com/d/1aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI3kM5oQ7sU9w/edit"},
        {"url": "https://files.example.com/get?token=abcdef0123456789&name=report.pdf"},
        {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
        {"query": "전화 010-1234-5678 어디 번호"},
    ],
)
def test_ordinary_searches_and_addresses_go_out(arguments: dict[str, Any]) -> None:
    tool = FakeTool(
        "search_online", PermissionGrade.READ, outbound_fields=frozenset({"query", "url"})
    )

    decision = decide_grade(tool, arguments, after_external_content=False)

    assert (decision.grade, decision.reasons) == (PermissionGrade.READ, ())
    assert decision.masked_fields == frozenset()


def test_only_the_fields_that_go_out_are_watched() -> None:
    kept = FakeTool("save_note", PermissionGrade.LIGHT, outbound_fields=frozenset({"title"}))

    decision = decide_grade(
        kept, {"title": "메모", "text": f"키는 {_FAKE_KEY}"}, after_external_content=False
    )

    # PC 안에 남는 인자는 보지 않습니다.
    assert decision.grade is PermissionGrade.LIGHT


def test_every_argument_of_a_tool_that_talks_outside_is_watched() -> None:
    tool = FakeTool("mcp_post", PermissionGrade.READ, sends_external=True)
    arguments = {"title": "안녕", "body": {"lines": ["첫 줄", f"token: {_FAKE_KEY}"]}, "count": 3}

    assert outbound_secret_fields(tool, arguments) == frozenset({"body"})
    decision = decide_grade(tool, arguments, after_external_content=False)
    assert decision.grade is PermissionGrade.FORBIDDEN


def test_a_grade_already_forbidden_keeps_its_own_reason() -> None:
    tool = FakeTool(
        "search_online",
        PermissionGrade.READ,
        raise_to=lambda _arguments: GradeRaise(PermissionGrade.FORBIDDEN, "막아 둔 주소입니다."),
        outbound_fields=frozenset({"query"}),
    )

    decision = decide_grade(tool, {"query": _FAKE_KEY}, after_external_content=False)

    assert decision.reasons == ("막아 둔 주소입니다.",)
    # 그래도 활동 기록에서는 가립니다.
    assert decision.masked_fields == frozenset({"query"})


@pytest.mark.parametrize(
    ("grade", "expected"),
    [
        (PermissionGrade.READ, False),
        (PermissionGrade.LIGHT, False),
        (PermissionGrade.REVERSIBLE, True),
        (PermissionGrade.IRREVERSIBLE, True),
        (PermissionGrade.FORBIDDEN, False),
    ],
)
def test_only_grades_two_and_three_ask_for_approval(grade: PermissionGrade, expected: bool) -> None:
    assert needs_approval(grade) is expected


# ── 거부 ───────────────────────────────────────────────


@pytest.mark.parametrize("channel", list(RequestChannel))
def test_forbidden_grade_is_refused_on_every_channel(channel: RequestChannel) -> None:
    tool = FakeTool(
        "delete", PermissionGrade.REVERSIBLE, raise_to=_raise_on_permanent, unattended_allowed=True
    )
    decision = decide_grade(tool, {"path": "C:\\Windows\\System32"}, after_external_content=False)

    assert refusal_reason(tool, decision, channel) == "시스템 폴더는 지울 수 없습니다."


def test_forbidden_base_grade_has_a_default_reason() -> None:
    tool = FakeTool("pay", PermissionGrade.FORBIDDEN)
    decision = decide_grade(tool, {}, after_external_content=False)

    assert refusal_reason(tool, decision, RequestChannel.VOICE) == FORBIDDEN_REASON


def test_attended_channels_are_not_refused_below_forbidden() -> None:
    tool = FakeTool("delete", PermissionGrade.IRREVERSIBLE)
    decision = decide_grade(tool, {}, after_external_content=False)

    assert refusal_reason(tool, decision, RequestChannel.VOICE) is None
    assert refusal_reason(tool, decision, RequestChannel.SCREEN) is None


def test_unattended_runs_only_allowed_tools_without_approval() -> None:
    allowed = FakeTool("search", PermissionGrade.READ, unattended_allowed=True)
    not_allowed = FakeTool("open", PermissionGrade.LIGHT)
    needs_asking = FakeTool("sleep", PermissionGrade.REVERSIBLE, unattended_allowed=True)

    def reason(tool: FakeTool) -> str | None:
        decision = decide_grade(tool, {}, after_external_content=False)
        return refusal_reason(tool, decision, RequestChannel.UNATTENDED)

    assert reason(allowed) is None
    assert reason(not_allowed) == UNATTENDED_TOOL_REASON
    assert reason(needs_asking) == UNATTENDED_GRADE_REASON


def _unattended_reason(
    tool: FakeTool, allowed: PermissionGrade, *, after_external_content: bool = False
) -> str | None:
    """예약에 허락해 둔 등급으로 무인 실행의 거부 까닭을 냅니다."""
    decision = decide_grade(tool, {}, after_external_content=after_external_content)
    return refusal_reason(
        tool,
        decision,
        RequestChannel.UNATTENDED,
        unattended_grade=allowed,
        after_external_content=after_external_content,
    )


def test_a_schedule_opens_tools_up_to_the_grade_it_was_given() -> None:
    """예약마다 허락해 둔 등급까지만 묻지 않고 수행합니다(SC-04)."""
    look = FakeTool("look", PermissionGrade.READ, unattended_allowed=True)
    peek = FakeTool("peek", PermissionGrade.READ)
    note = FakeTool("note", PermissionGrade.LIGHT)
    move = FakeTool("move", PermissionGrade.REVERSIBLE)
    wipe = FakeTool("wipe", PermissionGrade.IRREVERSIBLE)

    # 0등급만: 사람이 없어도 되는 것으로 표시해 둔 조회 도구만 씁니다.
    read_only = PermissionGrade.READ
    assert _unattended_reason(look, read_only) is None
    assert _unattended_reason(peek, read_only) == UNATTENDED_TOOL_REASON
    assert _unattended_reason(note, read_only) == UNATTENDED_TOOL_REASON

    # 1등급까지: 그 밖의 내장 도구도 1등급까지 씁니다.
    light = PermissionGrade.LIGHT
    assert _unattended_reason(peek, light) is None
    assert _unattended_reason(note, light) is None
    assert _unattended_reason(move, light) == UNATTENDED_TOOL_REASON

    # 2등급까지: 승인이 필요하던 동작도 미리 허락한 것으로 봅니다. 3등급은 고를 수 없습니다.
    reversible = PermissionGrade.REVERSIBLE
    assert _unattended_reason(move, reversible) is None
    assert _unattended_reason(wipe, reversible) == UNATTENDED_TOOL_REASON


def test_a_schedule_never_opens_a_grade_raised_past_its_limit() -> None:
    raised = FakeTool(
        "clean",
        PermissionGrade.LIGHT,
        raise_to=lambda _arguments: GradeRaise(PermissionGrade.REVERSIBLE, "여러 파일을 옮깁니다."),
    )

    assert _unattended_reason(raised, PermissionGrade.LIGHT) == UNATTENDED_GRADE_REASON
    assert _unattended_reason(raised, PermissionGrade.REVERSIBLE) is None


def test_a_schedule_never_runs_mcp_tools() -> None:
    outside = FakeTool("outside", PermissionGrade.READ, location=ExecutionLocation.MCP)

    assert _unattended_reason(outside, PermissionGrade.REVERSIBLE) == UNATTENDED_TOOL_REASON


def test_a_schedule_only_looks_after_reading_outside_content() -> None:
    """읽은 글 속의 지시로 움직이지 않도록, 외부 내용을 읽은 뒤에는 허락한 등급이 높아도 조회만 합니다."""
    look = FakeTool("look", PermissionGrade.READ, unattended_allowed=True)
    note = FakeTool("note", PermissionGrade.LIGHT)
    move = FakeTool("move", PermissionGrade.REVERSIBLE)
    allowed = PermissionGrade.REVERSIBLE

    assert _unattended_reason(look, allowed, after_external_content=True) is None
    for tool in (note, move):
        reason = _unattended_reason(tool, allowed, after_external_content=True)
        assert reason == UNATTENDED_EXTERNAL_REASON


def test_registry_tells_an_unattended_turn_every_built_in_tool() -> None:
    registry = ToolRegistry(
        [
            FakeTool("look", PermissionGrade.READ, unattended_allowed=True),
            FakeTool("note", PermissionGrade.LIGHT),
            FakeTool("move", PermissionGrade.REVERSIBLE),
            FakeTool("outside", PermissionGrade.READ, location=ExecutionLocation.MCP),
        ]
    )

    def names(allowed: PermissionGrade) -> list[str]:
        return [d.name for d in registry.definitions(unattended_grade=allowed)]

    # 허락한 등급을 넘는 도구도 알려 줍니다. 알려 주지 않으면 모델이 한 것처럼 지어낼 수 있습니다.
    # 부르면 게이트웨이가 등급대로 거부합니다. 바깥 프로그램(MCP)의 도구는 알려 주지 않습니다.
    assert names(PermissionGrade.READ) == ["look", "note", "move"]
    assert names(PermissionGrade.REVERSIBLE) == ["look", "note", "move"]
    assert len(registry.definitions()) == 4


# ── 등록부 ─────────────────────────────────────────────────


def test_registry_keeps_registration_order() -> None:
    registry = ToolRegistry(
        [
            FakeTool("b_tool", PermissionGrade.READ),
            FakeTool("a_tool", PermissionGrade.LIGHT, unattended_allowed=True),
        ]
    )

    assert [d.name for d in registry.definitions()] == ["b_tool", "a_tool"]
    assert [d.name for d in registry.definitions(unattended_grade=PermissionGrade.READ)] == [
        "b_tool",
        "a_tool",
    ]
    assert registry.get("a_tool") is not None
    assert registry.get("missing") is None


def test_registry_refuses_duplicates_and_bad_definitions() -> None:
    registry = ToolRegistry([FakeTool("open", PermissionGrade.LIGHT)])

    with pytest.raises(DuplicateToolError):
        registry.register(FakeTool("open", PermissionGrade.READ))
    with pytest.raises(InvalidToolSchemaError):
        registry.register(FakeTool("bad", PermissionGrade.READ, parameters={"type": 3}))
    with pytest.raises(ValidationError):
        registry.register(FakeTool("이름 틀림", PermissionGrade.READ))
    assert [tool.spec.name for tool in registry.all()] == ["open"]


def test_registry_can_take_a_tool_out() -> None:
    registry = ToolRegistry(
        [FakeTool("open", PermissionGrade.LIGHT), FakeTool("close", PermissionGrade.LIGHT)]
    )

    registry.unregister("open")
    registry.unregister("missing")

    assert [tool.spec.name for tool in registry.all()] == ["close"]
    assert registry.get("open") is None


def test_catalog_leaves_out_mcp_tools() -> None:
    """도구 창의 내장 도구 탭에는 MCP 서버의 도구를 보이지 않습니다. MCP 서버 탭이 따로 보입니다."""
    registry = ToolRegistry(
        [
            FakeTool("open", PermissionGrade.LIGHT),
            FakeTool("notes.search", PermissionGrade.READ, location=ExecutionLocation.MCP),
        ]
    )

    assert [item.name for item in registry.catalog().items] == ["open"]
    assert [d.name for d in registry.definitions()] == [
        "open",
        "notes.search",
    ]
