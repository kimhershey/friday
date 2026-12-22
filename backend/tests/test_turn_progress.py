"""
@file test_turn_progress.py
@description 턴의 진행(SVC-TOOL)이 멈췄을 때의 보고를 바르게 만드는지 확인합니다(AG-03).
@module backend.tests.test_turn_progress
"""

import pytest

from backend.app.services.turn_progress import (
    MAX_REPORTED_TITLES,
    StepState,
    TurnProgress,
    join_titles,
    stop_note,
)
from backend.app.services.voice_phrases import NOTICE_STOPPED, stop_notice
from harness.messages import SourceRef, StopReport
from shared.domain.tools import ExecutionOutcome


def test_turn_without_tools_has_nothing_to_report() -> None:
    assert TurnProgress().report() is None
    assert stop_notice(None) == NOTICE_STOPPED


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (ExecutionOutcome.SUCCEEDED, StepState.DONE),
        (ExecutionOutcome.FAILED, StepState.FAILED),
        # 시간 제한을 넘긴 일과 수행하다 멈춘 일은 끝났는지 알 수 없습니다.
        (ExecutionOutcome.TIMED_OUT, StepState.UNFINISHED),
        (ExecutionOutcome.CANCELLED, StepState.UNFINISHED),
    ],
)
def test_started_step_closes_by_its_outcome(outcome: ExecutionOutcome, expected: StepState) -> None:
    step = TurnProgress().begin("파일 옮기기")
    step.start()

    step.close(outcome)

    assert step.state is expected


@pytest.mark.parametrize(
    "outcome",
    [
        ExecutionOutcome.DENIED,
        ExecutionOutcome.REFUSED,
        ExecutionOutcome.APPROVAL_TIMED_OUT,
        ExecutionOutcome.CANCELLED,
    ],
)
def test_step_that_never_started_is_reported_as_not_done(outcome: ExecutionOutcome) -> None:
    step = TurnProgress().begin("파일 지우기")

    step.close(outcome)

    assert step.state is StepState.SKIPPED


def test_report_groups_steps_in_order_without_repeats() -> None:
    progress = TurnProgress()
    for title in ("기억 찾기", "기억 찾기", "기억하기"):
        step = progress.begin(title)
        step.start()
        step.close(ExecutionOutcome.SUCCEEDED)
    failed = progress.begin("창 닫기")
    failed.start()
    failed.close(ExecutionOutcome.FAILED)
    # 멈추는 순간에 수행 중이던 일과 아직 승인을 기다리던 일.
    progress.begin("파일 옮기기").start()
    progress.begin("기억 지우기")

    report = progress.report()

    assert report == StopReport(
        done=("기억 찾기", "기억하기"),
        failed=("창 닫기",),
        unfinished=("파일 옮기기",),
        skipped=("기억 지우기",),
    )


def test_long_lists_name_only_the_first_few() -> None:
    titles = tuple(f"일 {number}" for number in range(MAX_REPORTED_TITLES + 2))

    assert join_titles(titles) == "일 0, 일 1, 일 2 외 2가지"
    assert join_titles(titles[:2]) == "일 0, 일 1"


def test_note_for_the_model_says_what_was_and_was_not_done() -> None:
    report = StopReport(done=("기억 찾기",), skipped=("기억 지우기",))

    note = stop_note(report)

    assert "마친 일: 기억 찾기." in note
    assert "하지 않은 일: 기억 지우기." in note
    assert "실패한 일" not in note
    assert "이어서 하지 않습니다" in note


def test_spoken_notice_picks_the_particle_by_the_last_letter() -> None:
    report = StopReport(
        done=("기억 찾기",),
        failed=("창 닫음",),
        unfinished=("파일 1", "b", "c", "d"),
        skipped=("volume",),
    )

    assert stop_notice(report) == (
        "네, 멈췄습니다. 기억 찾기는 이미 마쳤습니다. 창 닫음은 실패했습니다. "
        "파일 1, b, c 외 1가지는 하던 중에 멈춰서, 끝났는지 확인이 필요합니다. "
        "volume는 하지 않았습니다."
    )


def test_the_same_article_under_two_addresses_is_cited_once() -> None:
    progress = TurnProgress()

    progress.cite(
        (
            SourceRef(
                title="양자 컴퓨팅이란 무엇인가요? | IBM",
                url="https://www.ibm.com/kr-ko/topics/quantum",
            ),
            SourceRef(
                title="양자 컴퓨팅이란 무엇인가요? | Ibm", url="https://ibm.com/kr-ko/think/quantum"
            ),
            SourceRef(title="양자 컴퓨팅이란 무엇인가요? | IBM", url="https://example.org/quantum"),
        )
    )

    # 같은 사이트의 같은 제목은 한 줄만 남기고, 다른 사이트의 같은 제목은 둡니다.
    assert [source.url for source in progress.sources] == [
        "https://www.ibm.com/kr-ko/topics/quantum",
        "https://example.org/quantum",
    ]
