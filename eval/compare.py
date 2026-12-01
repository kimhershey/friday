"""
@file compare.py
@description 평가 하네스(HRN-EVAL-01) — 실행 명세나 모델을 바꿔도 되는지 두 번의 평가 결과로 판정합니다.
@module eval.compare

규칙: 고치려던 세트의 점수가 올라야 하고, 다른 세트의 점수가 1%p 넘게 내려가면 안 됩니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from eval.runner import SetReport

DEFAULT_TOLERANCE = 0.01


@dataclass(frozen=True)
class ChangeVerdict:
    """
    변경을 받아들일지의 판정.

    @param accepted: 받아들여도 되는지
    @param reasons: 받아들일 수 없는 까닭. 받아들일 때는 비어 있습니다.
    """

    accepted: bool
    reasons: tuple[str, ...]


def judge_change(
    baseline: Mapping[str, SetReport],
    candidate: Mapping[str, SetReport],
    *,
    target_set: str,
    tolerance: float = DEFAULT_TOLERANCE,
) -> ChangeVerdict:
    """
    바꾸기 전과 후의 평가 결과를 견줘 변경을 받아들일지 판정합니다.

    @param baseline: 바꾸기 전의 세트별 결과
    @param candidate: 바꾼 뒤의 세트별 결과
    @param target_set: 이번 변경으로 고치려던 세트
    @param tolerance: 다른 세트에서 봐주는 점수 하락(0.01이 1%p)
    """
    reasons: list[str] = []

    for set_id, before in baseline.items():
        after = candidate.get(set_id)
        if after is None:
            reasons.append(f"{set_id}: 바꾼 뒤의 결과가 없습니다")
            continue

        # 세트가 달라졌으면 점수를 견줄 수 없습니다.
        if after.set_version != before.set_version:
            reasons.append(f"{set_id}: 세트의 버전이 다릅니다")
            continue

        if set_id == target_set:
            if after.score <= before.score:
                reasons.append(
                    f"{set_id}: 고치려던 세트의 점수가 오르지 않았습니다"
                    f"({before.score:.1%} → {after.score:.1%})"
                )
            continue

        if after.score < before.score - tolerance:
            reasons.append(
                f"{set_id}: 점수가 {tolerance:.0%}p 넘게 내려갔습니다"
                f"({before.score:.1%} → {after.score:.1%})"
            )

    if target_set not in baseline:
        reasons.append(f"{target_set}: 바꾸기 전의 결과가 없습니다")
    return ChangeVerdict(accepted=not reasons, reasons=tuple(reasons))
