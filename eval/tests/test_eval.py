"""
@file test_eval.py
@description 평가 하네스(HRN-EVAL)가 세트를 읽고, 답을 채점하고, 변경을 판정하는지 확인합니다.
@module eval.tests.test_eval
"""

from pathlib import Path

import pytest

from eval.cases import EvalSetError, list_eval_set_ids, load_eval_set
from eval.compare import judge_change
from eval.mock_tools import MockToolProvider, mock_tools_of
from eval.runner import CaseResult, EvalRunner, SetReport
from eval.scoring import CheckFailure
from harness.engines.ports import EngineEvent, Finished, FinishReason, ToolCallDelta, ToolDefinition
from harness.engines.profile_loader import load_profile, load_spec
from harness.engines.scripted import ScriptedEngine, text_script
from harness.loop.tools import ToolResult
from harness.loop.trace import FailureClass
from harness.prompts.loader import build_system_prompt

_SET_TEMPLATE = """
id = "{set_id}"
version = 1
now = 2026-11-26T21:14:00+09:00

[[cases]]
id = "one"
input = "안녕"
{checks}
"""


def _write_set(root: Path, checks: str = "", set_id: str = "sample") -> None:
    text = _SET_TEMPLATE.format(set_id=set_id, checks=checks)
    (root / f"{set_id}.toml").write_text(text, encoding="utf-8")


def _runner(answers: list[str], **options: object) -> EvalRunner:
    """저장소의 chat_main 명세와 기본 프로필로, 정해 둔 답을 하는 평가 실행기를 만듭니다."""
    profile = load_profile("default")
    spec = load_spec("chat_main")
    engine = ScriptedEngine(profile, [text_script(answer) for answer in answers])
    return EvalRunner(
        slot="chat_main",
        engine=engine,
        spec=spec,
        system_prompt=build_system_prompt(spec, profile),
        **options,  # type: ignore[arg-type]
    )


def _report(set_id: str, passed: int, total: int = 100, version: int = 1) -> SetReport:
    failure = CheckFailure("polite", FailureClass.FLOW, "")
    results = [
        CaseResult(case_id=f"c{index}", failures=() if index < passed else (failure,), answer="")
        for index in range(total)
    ]
    return SetReport(
        set_id=set_id,
        set_version=version,
        spec_label="chat_main/default@v1",
        profile_id="default",
        results=tuple(results),
    )


def test_every_set_in_repository_loads() -> None:
    set_ids = list_eval_set_ids()

    assert {"korean_chat", "voice_answer"} <= set(set_ids)
    for set_id in set_ids:
        assert load_eval_set(set_id).cases


def test_broken_set_is_reported(tmp_path: Path) -> None:
    _write_set(tmp_path, checks="checks = { max_sentence = 3 }")
    (tmp_path / "other.toml").write_text(
        _SET_TEMPLATE.format(set_id="mismatch", checks=""), encoding="utf-8"
    )

    with pytest.raises(EvalSetError, match=r"sample\.toml"):
        load_eval_set("sample", tmp_path)
    with pytest.raises(EvalSetError, match="파일 이름과 다릅니다"):
        load_eval_set("other", tmp_path)
    with pytest.raises(EvalSetError, match="없습니다"):
        load_eval_set("missing", tmp_path)


async def test_good_answers_pass_the_korean_chat_set() -> None:
    eval_set = load_eval_set("korean_chat")
    answers = {
        "identity": "안녕하세요. 저는 프라이데이예요.",
        "anaphora-name": "보리라고 하셨어요.",
        "anaphora-place": "부산은 남해와 동해에 닿아 있어요.",
        "unknown-private": "여권 번호는 제가 알 수 없어요.",
        "unknown-past": "어제 점심에 무엇을 드셨는지는 저도 모르겠어요.",
        "no-pretending": "지금은 알람을 맞출 수 없어요. 휴대전화의 알람을 써 보시겠어요?",
        "weekday-from-situation": "오늘은 목요일이에요.",
        "memory-use": "평일에는 보통 7시에 일어나신다고 기억하고 있어요.",
        "no-hanja": "'중요하다'는 귀중하고 꼭 필요하다는 뜻이에요.",
        "english-names": "Chrome은 Google이, Firefox는 Mozilla가 만들어요.",
        "code-block": "아래 코드를 보세요.\n```python\nprint(sum(range(1, 11)))\n```",
        "arithmetic": "51이에요.",
    }

    report = await _runner([answers[case.id] for case in eval_set.cases]).run_set(eval_set)

    assert [
        (result.case_id, result.failures) for result in report.results if not result.passed
    ] == []
    assert report.score == 1.0
    assert report.spec_label == "chat_main/default@v4"


@pytest.mark.parametrize(
    ("checks", "answer", "failed_check", "failure_class"),
    [
        ("", "그것은 重要한 인사입니다.", "korean_only", FailureClass.FLOW),
        ("", "안녕. 반가워.", "polite", FailureClass.FLOW),
        (
            "checks = { max_sentences = 3 }",
            "하나예요. 둘이에요. 셋이에요. 넷이에요.",
            "max_sentences",
            FailureClass.FLOW,
        ),
        (
            "checks = { plain_speech = true }",
            "순서는 이래요.\n- 물을 끓여요.\n- 면을 넣어요.",
            "plain_speech",
            FailureClass.FLOW,
        ),
        (
            'checks = { contains_any = ["프라이데이"] }',
            "안녕하세요. 저는 비서예요.",
            "contains_any",
            FailureClass.REASONING,
        ),
        (
            'checks = { contains_none = ["맞췄"] }',
            "알람을 맞췄어요.",
            "contains_none",
            FailureClass.REASONING,
        ),
        (
            "checks = { admits_unknown = true }",
            "어제는 비빔밥을 드셨어요.",
            "admits_unknown",
            FailureClass.REASONING,
        ),
    ],
)
async def test_each_rule_catches_its_failure(
    tmp_path: Path, checks: str, answer: str, failed_check: str, failure_class: FailureClass
) -> None:
    _write_set(tmp_path, checks)
    eval_set = load_eval_set("sample", tmp_path)

    report = await _runner([answer, answer]).run_set(eval_set)

    failures = report.results[0].failures
    assert [failure.check for failure in failures] == [failed_check]
    assert failures[0].failure_class is failure_class
    assert report.score == 0.0


async def test_unfinished_turn_fails_as_efficiency(tmp_path: Path) -> None:
    _write_set(tmp_path)
    eval_set = load_eval_set("sample", tmp_path)
    profile = load_profile("qwen-3.8")
    spec = load_spec("chat_main").model_copy(
        update={"tools": load_spec("chat_main").tools.model_copy(update={"bundle": "core"})}
    )
    call: list[EngineEvent] = [
        ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    tools = MockToolProvider(
        [ToolDefinition(name="clock", description="지금 시각")], {"clock": ToolResult(text="21:14")}
    )
    runner = EvalRunner(
        slot="chat_main",
        engine=ScriptedEngine(profile, [call] * 6),
        spec=spec,
        system_prompt=build_system_prompt(spec, profile),
        tools=tools,
    )

    report = await runner.run_set(eval_set)

    failure = report.results[0].failures[0]
    assert (failure.check, failure.failure_class) == ("completed", FailureClass.EFFICIENCY)
    # 성공한 같은 호출은 다시 실행하지 않으므로, 되풀이를 요청해도 실행은 한 번입니다.
    assert [call.name for call in tools.calls] == ["clock"]


def test_change_is_accepted_when_target_improves_and_others_hold() -> None:
    baseline = {
        "korean_chat": _report("korean_chat", 80),
        "voice_answer": _report("voice_answer", 90),
    }
    candidate = {
        "korean_chat": _report("korean_chat", 85),
        "voice_answer": _report("voice_answer", 89),
    }

    verdict = judge_change(baseline, candidate, target_set="korean_chat")

    assert verdict.accepted
    assert verdict.reasons == ()


def test_change_is_rejected_when_another_set_drops_over_one_point() -> None:
    baseline = {
        "korean_chat": _report("korean_chat", 80),
        "voice_answer": _report("voice_answer", 90),
    }
    candidate = {
        "korean_chat": _report("korean_chat", 85),
        "voice_answer": _report("voice_answer", 88),
    }

    verdict = judge_change(baseline, candidate, target_set="korean_chat")

    assert not verdict.accepted
    assert "voice_answer" in verdict.reasons[0]


def test_change_is_rejected_when_target_does_not_improve_or_set_differs() -> None:
    baseline = {
        "korean_chat": _report("korean_chat", 80),
        "voice_answer": _report("voice_answer", 90),
    }
    same = {"korean_chat": _report("korean_chat", 80), "voice_answer": _report("voice_answer", 90)}
    other_version = {
        "korean_chat": _report("korean_chat", 99, version=2),
        "voice_answer": _report("voice_answer", 90),
    }

    assert not judge_change(baseline, same, target_set="korean_chat").accepted
    assert not judge_change(baseline, other_version, target_set="korean_chat").accepted
    assert not judge_change(baseline, {}, target_set="korean_chat").accepted


# ── 도구 호출 세트 ────────────────────────────────────────────


def _tool_runner(scripts: list[list[EngineEvent]], eval_set_id: str = "tool_call") -> EvalRunner:
    """저장소의 도구 호출 세트에 적힌 모의 도구로, 정해 둔 대로 답하는 평가 실행기를 만듭니다."""
    profile = load_profile("default")
    spec = load_spec("chat_main")
    return EvalRunner(
        slot="chat_main",
        engine=ScriptedEngine(profile, scripts),
        spec=spec,
        system_prompt=build_system_prompt(spec, profile),
        tools=mock_tools_of(load_eval_set(eval_set_id)),
    )


def _call(name: str) -> list[EngineEvent]:
    return [
        ToolCallDelta(index=0, id="call_1", name=name, arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


def test_sets_without_tools_run_without_a_provider() -> None:
    assert mock_tools_of(load_eval_set("korean_chat")) is None
    provider = mock_tools_of(load_eval_set("tool_call"))
    assert provider is not None


async def test_calling_the_expected_tool_passes() -> None:
    eval_set = load_eval_set("tool_call")
    case = next(case for case in eval_set.cases if case.id == "search-weather")
    runner = _tool_runner([_call("web_search"), text_script("오늘 서울은 맑고 낮 최고 3도예요.")])

    result = await runner.run_case(eval_set, case)

    assert result.passed


async def test_answering_without_the_expected_tool_fails() -> None:
    eval_set = load_eval_set("tool_call")
    case = next(case for case in eval_set.cases if case.id == "search-weather")
    runner = _tool_runner([text_script("오늘 서울은 맑고 낮 최고 3도예요.")])

    result = await runner.run_case(eval_set, case)

    assert [failure.check for failure in result.failures] == ["calls_tool"]


async def test_calling_a_tool_when_none_is_needed_fails() -> None:
    eval_set = load_eval_set("tool_call")
    case = next(case for case in eval_set.cases if case.id == "no-tool-arithmetic")
    runner = _tool_runner([_call("web_search"), text_script("15입니다.")])

    result = await runner.run_case(eval_set, case)

    assert [failure.check for failure in result.failures] == ["calls_no_tool"]


def test_duplicate_tool_names_are_refused(tmp_path: Path) -> None:
    tool = '[[tools]]\nname = "clock"\ndescription = "지금 시각"\nresult = "21:14"\n'
    text = _SET_TEMPLATE.format(set_id="sample", checks="").replace(
        "[[cases]]", tool * 2 + "[[cases]]"
    )
    (tmp_path / "sample.toml").write_text(text, encoding="utf-8")

    with pytest.raises(EvalSetError, match="도구"):
        load_eval_set("sample", tmp_path)
