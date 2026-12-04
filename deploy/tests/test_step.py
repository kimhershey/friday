"""
@file test_step.py
@description 설치 단계를 목록의 순서대로 돌리는 실행기를 확인합니다(PRE-14).
@module deploy.tests.test_step
"""

from deploy.step import StepReport, StepResult, StepStatus, is_complete, run_steps


class _Step:
    """정해 둔 결과를 돌려주고, 불린 일을 적어 두는 단계."""

    def __init__(
        self,
        step_id: str,
        *,
        checked: StepStatus,
        applied: StepStatus = StepStatus.DONE,
        optional: bool = False,
        raises: bool = False,
    ) -> None:
        self.id = step_id
        self.title = f"{step_id} 단계"
        self.optional = optional
        self._checked = checked
        self._applied = applied
        self._raises = raises
        self.calls: list[str] = []

    async def check(self) -> StepResult:
        self.calls.append("check")
        if self._raises:
            raise RuntimeError("고장")
        return StepResult(self._checked, "본 결과")

    async def apply(self) -> StepResult:
        self.calls.append("apply")
        return StepResult(self._applied, "맞춘 결과")


def _statuses(reports: list[StepReport]) -> list[StepStatus]:
    return [report.result.status for report in reports]


async def test_steps_already_in_place_are_not_applied() -> None:
    step = _Step("a", checked=StepStatus.OK)

    reports = await run_steps([step], apply=True)

    assert step.calls == ["check"]
    assert _statuses(reports) == [StepStatus.OK]
    assert is_complete(reports)


async def test_missing_steps_are_applied_in_order() -> None:
    first = _Step("a", checked=StepStatus.ACTION)
    second = _Step("b", checked=StepStatus.ACTION)
    seen: list[str] = []

    reports = await run_steps(
        [first, second], apply=True, report=lambda report: seen.append(report.step_id)
    )

    assert first.calls == ["check", "apply"]
    assert _statuses(reports) == [StepStatus.DONE, StepStatus.DONE]
    assert seen == ["a", "b"]


async def test_check_only_never_applies() -> None:
    step = _Step("a", checked=StepStatus.ACTION)
    later = _Step("b", checked=StepStatus.OK)

    reports = await run_steps([step, later], apply=False)

    assert step.calls == ["check"]
    # 점검은 앞 단계가 풀리지 않아도 끝까지 봅니다.
    assert _statuses(reports) == [StepStatus.ACTION, StepStatus.OK]
    assert not is_complete(reports)


async def test_an_unresolved_required_step_stops_the_rest() -> None:
    broken = _Step("a", checked=StepStatus.ACTION, applied=StepStatus.FAILED)
    later = _Step("b", checked=StepStatus.ACTION)

    reports = await run_steps([broken, later], apply=True)

    assert later.calls == []
    assert _statuses(reports) == [StepStatus.FAILED, StepStatus.NOT_RUN]
    assert not is_complete(reports)


async def test_an_unresolved_optional_step_does_not_stop_the_rest() -> None:
    choice = _Step("a", checked=StepStatus.ACTION, applied=StepStatus.ACTION, optional=True)
    later = _Step("b", checked=StepStatus.ACTION)

    reports = await run_steps([choice, later], apply=True)

    assert _statuses(reports) == [StepStatus.ACTION, StepStatus.DONE]
    assert is_complete(reports)


async def test_skipped_steps_are_not_touched() -> None:
    step = _Step("a", checked=StepStatus.ACTION)

    reports = await run_steps([step], apply=True, skipped=["a"])

    assert step.calls == []
    assert _statuses(reports) == [StepStatus.SKIPPED]
    assert is_complete(reports)


async def test_an_error_inside_a_step_is_reported_as_failure() -> None:
    step = _Step("a", checked=StepStatus.OK, raises=True)

    reports = await run_steps([step], apply=True)

    assert _statuses(reports) == [StepStatus.FAILED]
    assert "고장" in reports[0].result.detail
