"""
@file test_screen_operator.py
@description 화면 조작의 한 걸음(화면을 보이고 동작 하나를 받음)을 대본 엔진으로 확인합니다(PC-06).
@module harness.tests.test_screen_operator
"""

import json

import pytest

from harness.engines.errors import EngineUnavailableError
from harness.engines.input_conversion import convert_messages
from harness.engines.ports import EngineEvent, Finished, FinishReason, ToolCallDelta
from harness.engines.profile import ImageInput, InputKind, ModelProfile, ToolDelivery
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.screen_operator import (
    CLICK_TIMES_MAX,
    SCREEN_ACTION_TOOLS,
    ElementLine,
    PastStep,
    ScreenOperator,
    ScreenStep,
    ScreenStepError,
    ScreenView,
    StepKind,
    describe_view,
    parse_step,
)
from harness.messages import ImagePart, Role
from harness.tests.support import make_profile

_KEY = "captures/screen/0003.png"
_URL = "data:image/png;base64,AAAA"
_PROMPT = "화면을 보며 한 동작씩 합니다."
_VIEW = ScreenView(
    storage_key=_KEY,
    image_url=_URL,
    image_width=896,
    image_height=672,
    window="제목 없음 - 메모장",
    elements=(
        ElementLine(number=1, kind="메뉴", name="파일"),
        ElementLine(number=2, kind="단추", name="저장", is_enabled=False),
        ElementLine(number=3, kind="입력 칸", name=""),
    ),
)


def _profile() -> ModelProfile:
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=896, max_images=2),
    )


def _call(name: str, **arguments: object) -> list[EngineEvent]:
    """도구 호출 하나로 끝나는 대본."""
    return [
        ToolCallDelta(index=0, id="call_1", name=name, arguments=json.dumps(arguments)),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


def _operator(*scripts: Script, recent_steps: int = 5) -> tuple[ScreenOperator, ScriptedEngine]:
    engine = ScriptedEngine(_profile(), list(scripts))
    operator = ScreenOperator(
        engine=engine, prompt=_PROMPT, max_tokens=400, recent_steps=recent_steps
    )
    return operator, engine


# ── 도구 호출을 동작으로 옮기기 ───────────────────────────


def test_pointing_by_number_wins_over_a_spot() -> None:
    step = parse_step("click", {"element": 2, "x": 10, "y": 20})

    assert step == ScreenStep(kind=StepKind.CLICK, element=2)


def test_pointing_by_a_spot_when_there_is_no_number() -> None:
    step = parse_step("double_click", {"x": "120", "y": 340})

    assert step == ScreenStep(kind=StepKind.DOUBLE_CLICK, x=120, y=340)


@pytest.mark.parametrize("name", ["click", "double_click", "right_click", "hover"])
def test_pointing_needs_a_target(name: str) -> None:
    with pytest.raises(ScreenStepError, match="번호"):
        parse_step(name, {"x": 10})


def test_number_that_is_not_a_number_is_refused() -> None:
    with pytest.raises(ScreenStepError, match="element"):
        parse_step("click", {"element": "저장"})
    with pytest.raises(ScreenStepError, match="element"):
        parse_step("click", {"element": True})


def test_a_click_can_be_repeated_up_to_the_limit() -> None:
    assert parse_step("click", {"element": 1, "times": 20}).times == 20
    assert parse_step("click", {"element": 1, "times": 500}).times == CLICK_TIMES_MAX
    assert parse_step("click", {"element": 1, "times": 0}).times == 1
    assert parse_step("click", {"element": 1}).times == 1
    # 연달아 하는 것은 누르기뿐입니다.
    assert parse_step("double_click", {"element": 1, "times": 5}).times == 1


def test_the_click_tool_offers_a_count() -> None:
    click = next(tool for tool in SCREEN_ACTION_TOOLS if tool.name == "click")

    assert click.parameters["properties"]["times"]["maximum"] == CLICK_TIMES_MAX


def test_view_says_no_more_actions_are_left_when_none_are() -> None:
    text = describe_view(goal="저장한다", view=_VIEW, past=[], skipped=0, steps_left=0)

    assert text.split("\n")[-1].startswith("[남은 동작 수] 0 — 더 동작할 수 없습니다.")


def test_scroll_defaults_to_three_notches_down_without_a_target() -> None:
    assert parse_step("scroll", {}) == ScreenStep(kind=StepKind.SCROLL, notches=-3)
    assert parse_step("scroll", {"direction": "up", "amount": 99}).notches == 10
    assert parse_step("scroll", {"element": 3, "direction": "down", "amount": 2}) == ScreenStep(
        kind=StepKind.SCROLL, element=3, notches=-2
    )
    with pytest.raises(ScreenStepError, match="방향"):
        parse_step("scroll", {"direction": "left"})


def test_keys_are_split_and_lowered() -> None:
    assert parse_step("press_keys", {"keys": " Ctrl + Shift+S "}).keys == ("ctrl", "shift", "s")
    assert parse_step("press_keys", {"keys": "enter"}).keys == ("enter",)
    with pytest.raises(ScreenStepError, match="누를 키"):
        parse_step("press_keys", {"keys": " + "})


def test_text_is_kept_as_written() -> None:
    assert parse_step("type_text", {"text": " 안녕 "}).text == " 안녕 "
    with pytest.raises(ScreenStepError, match="적을 글"):
        parse_step("type_text", {"text": "  "})


def test_ending_steps_carry_their_note() -> None:
    assert parse_step("done", {"summary": " 저장했습니다. "}) == ScreenStep(
        kind=StepKind.DONE, note="저장했습니다."
    )
    assert parse_step("fail", {"reason": "단추가 없습니다."}).note == "단추가 없습니다."
    assert parse_step("wait", {}) == ScreenStep(kind=StepKind.WAIT)


def test_unknown_tool_is_refused() -> None:
    with pytest.raises(ScreenStepError, match="없는 도구"):
        parse_step("run_shell", {"command": "dir"})


def test_every_step_kind_has_a_tool_in_a_fixed_order() -> None:
    assert [tool.name for tool in SCREEN_ACTION_TOOLS] == [kind.value for kind in StepKind]


# ── 모델에 보일 글 ────────────────────────────────────────


def test_view_lists_the_goal_elements_and_past_steps() -> None:
    past = [PastStep(action='1번 메뉴 "파일": 누름', result="했습니다")]

    text = describe_view(goal=" 파일을 저장한다 ", view=_VIEW, past=past, skipped=0, steps_left=9)

    assert text.split("\n") == [
        "[목표] 파일을 저장한다",
        "[찍은 창] 제목 없음 - 메모장",
        "[그림 크기] 가로 896, 세로 672",
        "[화면 요소]",
        '1. 메뉴 "파일"',
        '2. 단추 "저장" (쓸 수 없음)',
        '3. 입력 칸 ""',
        "[지금까지 한 동작]",
        '1) 1번 메뉴 "파일": 누름 → 했습니다',
        "[남은 동작 수] 9",
    ]


def test_view_says_so_when_there_is_nothing_to_list() -> None:
    bare = ScreenView(
        storage_key=_KEY, image_url=_URL, image_width=640, image_height=480, elements_cut=True
    )

    lines = describe_view(goal="닫는다", view=bare, past=[], skipped=0, steps_left=1).split("\n")

    assert "(읽은 요소가 없습니다. 그림을 보고 자리로 가리켜야 합니다)" in lines
    assert "(요소가 더 있지만 여기까지만 적었습니다)" in lines
    assert "(아직 없습니다)" in lines
    assert not any(line.startswith("[찍은 창]") for line in lines)


# ── 한 걸음 ───────────────────────────────────────────────


async def test_the_picture_goes_first_and_only_screen_actions_are_offered() -> None:
    operator, engine = _operator(_call("click", element=1))

    step = await operator.decide(goal="파일 메뉴를 연다", view=_VIEW, past=[], steps_left=10)

    assert step == ScreenStep(kind=StepKind.CLICK, element=1)
    request = engine.requests[0]
    system, user = request.messages
    assert (system.role, system.text) == (Role.SYSTEM, _PROMPT)
    assert user.parts[0] == ImagePart(storage_key=_KEY)
    assert user.text.startswith("[목표] 파일 메뉴를 연다")
    assert request.tools == SCREEN_ACTION_TOOLS
    assert request.image_urls == {_KEY: _URL}
    assert request.generation.temperature == 0.1
    assert request.generation.max_tokens == 400
    # 답은 늘 동작 하나라 엔진이 출력을 도구 호출로 묶게 합니다(글로 도구 이름만 적고 끝내지 않게).
    assert request.require_tool is True
    wire = convert_messages(request.messages, engine.profile, request.image_urls)[-1]
    assert [part["type"] for part in wire["content"]] == ["image_url", "text"]


async def test_only_the_recent_steps_are_shown() -> None:
    operator, engine = _operator(_call("wait"), recent_steps=2)
    past = [PastStep(action=f"동작 {number}", result="했습니다") for number in range(1, 5)]

    await operator.decide(goal="목표", view=_VIEW, past=past, steps_left=6)

    text = engine.requests[0].messages[1].text
    assert "(앞의 2개는 줄였습니다)" in text
    assert "동작 2 →" not in text
    assert "3) 동작 3 → 했습니다" in text
    assert "4) 동작 4 → 했습니다" in text


async def test_an_answer_without_a_tool_call_is_asked_again_once() -> None:
    operator, engine = _operator(
        text_script("저장 단추를 누르겠습니다."), _call("click", element=1)
    )

    step = await operator.decide(goal="저장한다", view=_VIEW, past=[], steps_left=3)

    assert step.kind is StepKind.CLICK
    assert len(engine.requests) == 2
    second = engine.requests[1].messages[1].text
    assert "[알림] 앞의 답은 쓸 수 없었습니다(도구를 부르지 않았습니다)" in second


async def test_two_unusable_answers_in_a_row_give_up() -> None:
    operator, engine = _operator(_call("click"), _call("run_shell", command="dir"))

    with pytest.raises(ScreenStepError, match="없는 도구"):
        await operator.decide(goal="저장한다", view=_VIEW, past=[], steps_left=3)

    assert len(engine.requests) == 2


async def test_giving_up_without_a_tool_call_records_only_the_shape_of_the_answer() -> None:
    operator, engine = _operator(text_script("type_text\n12"), text_script("12"))

    with pytest.raises(ScreenStepError) as raised:
        await operator.decide(goal="12를 적는다", view=_VIEW, past=[], steps_left=3)

    # 모델에 다시 묻고 사용자에게 보이는 까닭은 그대로 두고, 로그에 남길 모양에는 글의 내용을 넣지 않습니다.
    assert raised.value.reason == "도구를 부르지 않았습니다"
    assert raised.value.shape == "글 2자, 끝남 stop"
    assert len(engine.requests) == 2


async def test_several_tool_calls_at_once_are_not_accepted() -> None:
    two_calls: list[EngineEvent] = [
        ToolCallDelta(index=0, id="a", name="click", arguments='{"element": 1}'),
        ToolCallDelta(index=1, id="b", name="press_keys", arguments='{"keys": "enter"}'),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    operator, _ = _operator(two_calls, two_calls)

    with pytest.raises(ScreenStepError, match="여러 개"):
        await operator.decide(goal="저장한다", view=_VIEW, past=[], steps_left=3)


async def test_broken_arguments_are_asked_again() -> None:
    broken: list[EngineEvent] = [
        ToolCallDelta(index=0, id="a", name="click", arguments='{"element": '),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    operator, engine = _operator(broken, _call("done", summary="저장됨"))

    step = await operator.decide(goal="저장한다", view=_VIEW, past=[], steps_left=3)

    assert step == ScreenStep(kind=StepKind.DONE, note="저장됨")
    assert len(engine.requests) == 2


async def test_engine_failure_is_passed_on() -> None:
    operator, _ = _operator(EngineUnavailableError("엔진이 꺼져 있음"))

    with pytest.raises(EngineUnavailableError):
        await operator.decide(goal="저장한다", view=_VIEW, past=[], steps_left=3)


def test_operator_tells_whether_the_model_can_see() -> None:
    seeing, _ = _operator()
    blind = ScreenOperator(
        engine=ScriptedEngine(make_profile(), []), prompt=_PROMPT, max_tokens=10, recent_steps=1
    )

    assert seeing.can_see
    assert seeing.long_side == 896
    assert not blind.can_see


async def test_a_model_without_engine_tools_is_not_forced_to_call_one() -> None:
    engine = ScriptedEngine(
        make_profile(
            inputs=(InputKind.TEXT, InputKind.IMAGE),
            image=ImageInput(tokens_per_image=256, recommended_long_side=896, max_images=2),
            tool_delivery=ToolDelivery.TEXT,
        ),
        [_call("click", element=1)],
    )
    operator = ScreenOperator(engine=engine, prompt=_PROMPT, max_tokens=400, recent_steps=5)

    await operator.decide(goal="파일 메뉴를 연다", view=_VIEW, past=[], steps_left=10)

    # 도구를 지시문에 적어 주는 모델에는 엔진이 묶을 도구 목록이 없습니다.
    assert engine.requests[0].require_tool is False
