"""
@file profile_match.py
@description 모델 가져오기(SCH-JOBS) — 모델의 이름으로 맞는 프로필을 고릅니다(EX-06).
@module scheduler.jobs.model_import.profile_match
"""

from collections.abc import Iterable, Sequence

from harness.engines.profile import ModelProfile


def _normalize(text: str) -> str:
    return text.lower().replace("_", "-")


def choose_profile(names: Iterable[str | None], profiles: Sequence[ModelProfile]) -> str | None:
    """
    모델의 이름들에 프로필의 계열 이름이 들어 있는지 보고 프로필을 고릅니다.
    여러 프로필이 맞으면 가장 긴 계열 이름이 맞은 것을 고릅니다.

    @param names: 등록한 이름, 파일에 적힌 이름, 구조 이름. 없는 값은 None
    @param profiles: 저장소의 프로필
    @returns 고른 프로필의 이름. 맞는 것이 없으면 None
    """
    haystacks = [_normalize(name) for name in names if name]
    best_id: str | None = None
    best_length = 0
    for profile in profiles:
        for pattern in profile.match:
            normalized = _normalize(pattern)
            is_match = any(normalized in haystack for haystack in haystacks)
            if is_match and len(normalized) > best_length:
                best_id, best_length = profile.id, len(normalized)
    return best_id
