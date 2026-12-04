"""
@file step.py
@description 설치(DEP-INST) — 설치 단계의 약속과, 단계를 목록의 순서대로 돌리는 실행기입니다(PRE-14).
@module deploy.step

단계마다 "지금 되어 있는지 보기(check)"와 "맞추기(apply)"가 있습니다.
설치는 되어 있지 않은 단계만 맞추고, 설치 뒤 점검은 보기만 합니다.
꼭 있어야 하는 단계가 풀리지 않으면 그 뒤의 단계는 하지 않습니다. 고를 수 있는 단계는 풀리지 않아도 이어 갑니다.
"""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class StepStatus(StrEnum):
    """단계 하나가 끝난 모습."""

    OK = "ok"  # 이미 되어 있음
    DONE = "done"  # 이번에 맞춤
    ACTION = "action"  # 사용자가 직접 해야 할 일이 있음
    FAILED = "failed"  # 하다가 실패함
    SKIPPED = "skipped"  # 건너뜀(사용자가 뺐거나, 이 PC에는 해당하지 않음)
    NOT_RUN = "not_run"  # 앞 단계가 풀리지 않아 하지 않음


_SETTLED = frozenset({StepStatus.OK, StepStatus.DONE, StepStatus.SKIPPED})


@dataclass(frozen=True)
class StepResult:
    """
    단계 하나의 결과.

    @param status: 끝난 모습
    @param detail: 한 줄 설명
    @param hints: 사용자가 이어서 할 일. 한 줄에 하나씩
    """

    status: StepStatus
    detail: str
    hints: tuple[str, ...] = ()

    @property
    def is_settled(self) -> bool:
        """더 할 일이 없는 결과인지."""
        return self.status in _SETTLED


class InstallStep(Protocol):
    """
    설치 단계 하나의 약속.

    id는 명령줄에서 단계를 고를 때 쓰는 이름이고, optional은 고를 수 있는 설치 항목인지입니다.
    """

    @property
    def id(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def optional(self) -> bool: ...

    async def check(self) -> StepResult:
        """지금 되어 있는지 봅니다. 아무것도 바꾸지 않습니다."""
        ...

    async def apply(self) -> StepResult:
        """되어 있지 않은 것을 맞춥니다. 맞출 수 없는 단계는 할 일을 알려 줍니다."""
        ...


@dataclass(frozen=True)
class StepReport:
    """
    실행기가 단계 하나를 돌린 기록.

    @param step_id: 단계의 이름
    @param title: 화면에 보이는 제목
    @param optional: 고를 수 있는 항목인지
    @param result: 결과
    """

    step_id: str
    title: str
    optional: bool
    result: StepResult

    @property
    def blocks(self) -> bool:
        """이 결과 때문에 설치가 끝나지 않은 것으로 보아야 하는지."""
        return not self.optional and not self.result.is_settled


Reporter = Callable[[StepReport], None]


async def run_steps(
    steps: Sequence[InstallStep],
    *,
    apply: bool,
    skipped: Collection[str] = (),
    report: Reporter = lambda _report: None,
) -> list[StepReport]:
    """
    단계를 목록의 순서대로 돌립니다.

    @param steps: 설치 단계의 목록
    @param apply: 되어 있지 않은 단계를 맞출지. False면 보기만 합니다(설치 뒤 점검).
    @param skipped: 건너뛸 단계의 이름
    @param report: 단계가 끝날 때마다 불리는 함수
    @returns: 단계마다의 기록
    """
    reports: list[StepReport] = []
    blocked = False
    for step in steps:
        result = await _run_one(step, apply=apply, skipped=skipped, blocked=blocked)
        step_report = StepReport(
            step_id=step.id, title=step.title, optional=step.optional, result=result
        )
        reports.append(step_report)
        report(step_report)
        # 맞추는 중에는, 꼭 있어야 하는 단계가 풀리지 않으면 뒤의 단계를 하지 않습니다.
        if apply and step_report.blocks:
            blocked = True
    return reports


async def _run_one(
    step: InstallStep, *, apply: bool, skipped: Collection[str], blocked: bool
) -> StepResult:
    """단계 하나를 보고, 필요하면 맞춥니다. 단계가 던진 오류는 실패로 적습니다."""
    if step.id in skipped:
        return StepResult(StepStatus.SKIPPED, "건너뛰었습니다.")
    if blocked:
        return StepResult(StepStatus.NOT_RUN, "앞 단계가 끝나지 않아 하지 않았습니다.")
    try:
        result = await step.check()
        if result.is_settled or not apply:
            return result
        return await step.apply()
    except Exception as error:
        return StepResult(StepStatus.FAILED, f"오류가 났습니다: {error}")


def is_complete(reports: Sequence[StepReport]) -> bool:
    """꼭 있어야 하는 단계가 모두 풀렸는지 봅니다."""
    return not any(report.blocks for report in reports)
