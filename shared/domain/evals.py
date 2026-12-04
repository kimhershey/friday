"""
@file evals.py
@description 공용 낱말(CMN) — 모델 평가의 상태, 작업 단계, 교체를 제안하는 기준입니다(TR-04, NF-17).
@module shared.domain.evals

백엔드(평가 요청과 교체 판정)와 작업 실행기(평가를 돌리는 처리기)가 같은 이름을 씁니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class EvalRunStatus(StrEnum):
    """평가 한 번의 상태."""

    RUNNING = "running"  # 차례를 기다리거나 돌리는 중
    DONE = "done"  # 끝까지 돌려 점수가 남
    FAILED = "failed"  # 돌리다 실패하거나 멈춤


class ModelEvalStep(StrEnum):
    """모델 평가 작업의 단계."""

    LOAD = "load"  # 모델을 시험 서버에 올림
    EVALUATE = "evaluate"  # 평가 세트를 차례로 돌림
    RECORD = "record"  # 점수를 적음


MODEL_EVAL_STEPS: tuple[ModelEvalStep, ...] = tuple(ModelEvalStep)

# 작업의 값에서 평가 번호를 담는 이름
EVAL_RUN_ID_PAYLOAD_KEY = "eval_run_id"

# 평가를 돌리는 자리. 이 자리의 실행 명세로 모든 세트를 돌립니다.
EVAL_SLOT = "chat_main"

# 교체를 제안하는 기준(TR-04): 전체 점수가 이만큼 넘게 오르고, 어느 세트도 이만큼 넘게 내리지 않아야 합니다.
REPLACE_MIN_GAIN = 0.02
REPLACE_MAX_SET_DROP = 0.01
# 대답 속도의 기준(초당 토큰 수). 잰 값이 있을 때만 봅니다.
MIN_TOKENS_PER_SECOND = 20.0


class ReplaceBlocker(StrEnum):
    """교체를 제안하지 못하는 까닭."""

    SETS_DIFFER = "sets_differ"  # 두 평가가 돌린 세트나 세트의 버전이 다름
    GAIN_TOO_SMALL = "gain_too_small"  # 전체 점수가 기준만큼 오르지 않음
    SET_DROPPED = "set_dropped"  # 어느 세트의 점수가 기준 넘게 내림
    TOO_SLOW = "too_slow"  # 대답 속도가 기준에 못 미침


@dataclass(frozen=True)
class SetScore:
    """
    평가 세트 하나의 점수.

    @param total: 항목 수
    @param passed: 통과한 항목 수
    """

    set_id: str
    set_version: int
    total: int
    passed: int

    @property
    def score(self) -> float:
        """통과한 비율(0~1)."""
        return self.passed / self.total if self.total else 0.0


@dataclass(frozen=True)
class SetChange:
    """세트 하나의 점수가 지금 모델에서 새 모델로 얼마나 바뀌었는지."""

    set_id: str
    before: float
    after: float

    @property
    def delta(self) -> float:
        """바뀐 양. 내렸으면 음수입니다."""
        return self.after - self.before


@dataclass(frozen=True)
class ReplaceVerdict:
    """
    새 모델로 바꿔도 되는지의 판정.

    @param before: 지금 모델의 전체 점수(0~1)
    @param after: 새 모델의 전체 점수(0~1)
    @param worst_set: 가장 많이 내린(가장 적게 오른) 세트. 견줄 세트가 없으면 None
    @param tokens_per_second: 새 모델의 초당 토큰 수. 잰 적이 없으면 None
    @param blockers: 교체를 제안하지 못하는 까닭. 비어 있으면 제안합니다.
    """

    before: float
    after: float
    worst_set: SetChange | None
    tokens_per_second: float | None
    blockers: tuple[ReplaceBlocker, ...]

    @property
    def gain(self) -> float:
        """전체 점수가 오른 양. 내렸으면 음수입니다."""
        return self.after - self.before

    @property
    def recommended(self) -> bool:
        """교체를 제안하는지."""
        return not self.blockers


def parse_set_scores(records: Sequence[Mapping[str, Any]]) -> tuple[SetScore, ...]:
    """
    평가 기록에 적힌 세트별 결과를 점수로 풉니다. 모양이 맞지 않는 줄은 건너뜁니다.

    @param records: eval_runs.sets에 적힌 값
    """
    scores: list[SetScore] = []
    for record in records:
        set_id = record.get("set_id")
        set_version = record.get("set_version")
        total = record.get("total")
        passed = record.get("passed")
        # 글자와 정수가 아닌 값이 든 줄은 버립니다.
        if not isinstance(set_id, str) or not isinstance(set_version, int):
            continue
        if not isinstance(total, int) or not isinstance(passed, int):
            continue
        scores.append(SetScore(set_id=set_id, set_version=set_version, total=total, passed=passed))
    return tuple(scores)


def overall_score(scores: Sequence[SetScore]) -> float:
    """
    모든 세트의 항목을 합친 전체 점수(0~1).

    @param scores: 세트별 점수
    """
    total = sum(score.total for score in scores)
    if total == 0:
        return 0.0
    return sum(score.passed for score in scores) / total


def judge_replacement(
    baseline: Sequence[SetScore],
    candidate: Sequence[SetScore],
    *,
    tokens_per_second: float | None,
) -> ReplaceVerdict:
    """
    지금 모델과 새 모델의 평가 결과를 견줘 교체를 제안할지 판정합니다(TR-04).

    전체 점수가 2%p 이상 오르고, 어느 세트도 1%p 넘게 내리지 않아야 합니다.
    도구 호출 세트도 세트 하나로 따로 보므로, 대화만 좋아지고 도구 호출이 나빠진 모델은 걸러집니다.
    속도는 잰 값이 있을 때만 보고, 초당 20토큰에 못 미치면 제안하지 않습니다.

    @param baseline: 지금 모델의 세트별 점수
    @param candidate: 새 모델의 세트별 점수
    @param tokens_per_second: 새 모델의 초당 토큰 수
    """
    blockers: list[ReplaceBlocker] = []
    before = overall_score(baseline)
    after = overall_score(candidate)

    # 1) 같은 세트의 같은 버전을 돌렸을 때만 점수를 견줄 수 있습니다.
    baseline_versions = {score.set_id: score.set_version for score in baseline}
    candidate_versions = {score.set_id: score.set_version for score in candidate}
    if not baseline_versions or baseline_versions != candidate_versions:
        blockers.append(ReplaceBlocker.SETS_DIFFER)

    # 2) 세트마다 바뀐 양을 셈해 가장 많이 내린 세트를 찾습니다.
    before_by_set = {score.set_id: score.score for score in baseline}
    changes = [
        SetChange(set_id=score.set_id, before=before_by_set[score.set_id], after=score.score)
        for score in candidate
        if score.set_id in before_by_set
    ]
    worst_set = min(changes, key=lambda change: change.delta) if changes else None

    # 3) 기준과 견줍니다. 소수 셈의 끝자리 오차로 판정이 갈리지 않게 반올림합니다.
    is_comparable = ReplaceBlocker.SETS_DIFFER not in blockers
    if is_comparable and round(after - before, 6) < REPLACE_MIN_GAIN:
        blockers.append(ReplaceBlocker.GAIN_TOO_SMALL)
    if (
        is_comparable
        and worst_set is not None
        and round(worst_set.delta, 6) < -REPLACE_MAX_SET_DROP
    ):
        blockers.append(ReplaceBlocker.SET_DROPPED)
    if tokens_per_second is not None and tokens_per_second < MIN_TOKENS_PER_SECOND:
        blockers.append(ReplaceBlocker.TOO_SLOW)

    return ReplaceVerdict(
        before=before,
        after=after,
        worst_set=worst_set,
        tokens_per_second=tokens_per_second,
        blockers=tuple(blockers),
    )
