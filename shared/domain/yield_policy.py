"""
@file yield_policy.py
@description 공용 낱말(CMN) — GPU를 양보할 프로그램의 목록과 양보하는 방식, 그리고 켜져 있는 프로그램에 맞는 운영 모드를 고르는 규칙입니다(NF-03).
@module shared.domain.yield_policy

목록은 백엔드가 설정 창에서 받아 settings 테이블에 적고, 작업 실행기의 GPU 관리자가 읽어
켜져 있는 프로그램과 견줍니다. 두 쪽이 같은 규칙으로 이름을 다듬고 견주도록 여기에 둡니다.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from shared.domain.operating_mode import OperatingMode


class YieldMethod(StrEnum):
    """
    GPU를 양보하는 방식.

    SMALL_MODEL은 양보 모드의 자리 배정(작은 모델)으로 바꾸고, UNLOAD는 GPU에 올린 것을 모두 내립니다.
    """

    SMALL_MODEL = "small_model"
    UNLOAD = "unload"


DEFAULT_YIELD_METHOD = YieldMethod.SMALL_MODEL

# 양보하는 방식마다 바꿔 들어가는 운영 모드.
_MODE_BY_METHOD: dict[YieldMethod, OperatingMode] = {
    YieldMethod.SMALL_MODEL: OperatingMode.YIELD,
    YieldMethod.UNLOAD: OperatingMode.MINIMAL,
}

# 양보하는 방식과 양보할 프로그램을 적어 두는 설정 키(settings 테이블).
YIELD_POLICY_SETTING_KEY = "gpu.yield_policy"
# 지금 어느 프로그램에 양보하고 있는지 적어 두는 설정 키. 양보하고 있지 않으면 값이 없습니다.
YIELDING_TO_SETTING_KEY = "gpu.yielding_to"

MAX_YIELD_PROGRAMS = 30
MAX_PROGRAM_NAME_LENGTH = 100

# 실행 파일의 이름에 쓸 수 없는 글자(Windows의 파일 이름 규칙)와 제어 문자.
_FORBIDDEN_CHARACTERS = re.compile(r'[<>:"|?*\x00-\x1f]')
_EXECUTABLE_SUFFIX = ".exe"


def normalize_program_name(text: str) -> str | None:
    """
    사용자가 적은 프로그램 이름을 실행 파일의 이름으로 다듬습니다.

    경로를 적었으면 끝의 파일 이름만 남기고, 둘레의 빈칸과 따옴표를 뗍니다.

    @param text: 적은 글(예: `game.exe`, `C:\\Games\\game.exe`)
    @returns 다듬은 이름. 이름으로 쓸 수 없으면 None
    """
    name = text.strip().strip('"').strip()
    # 경로를 적었으면 끝의 이름만 씁니다.
    name = re.split(r"[\\/]", name)[-1].strip()
    if name == "" or len(name) > MAX_PROGRAM_NAME_LENGTH:
        return None
    if _FORBIDDEN_CHARACTERS.search(name) is not None:
        return None
    # 이름 없이 확장자만 적은 것은 받지 않습니다.
    if program_key(name) == "":
        return None
    return name


def program_key(name: str) -> str:
    """
    두 이름이 같은 프로그램인지 견줄 때 쓰는 열쇠를 만듭니다.

    대소문자와 끝의 `.exe`는 가리지 않습니다(`Game.EXE`와 `game`은 같은 프로그램).

    @param name: 실행 파일의 이름
    @returns 견줄 때 쓰는 열쇠
    """
    key = name.strip().casefold()
    if key.endswith(_EXECUTABLE_SUFFIX):
        key = key[: -len(_EXECUTABLE_SUFFIX)]
    return key


@dataclass(frozen=True)
class YieldPolicy:
    """
    GPU를 양보하는 규칙.

    @param method: 양보하는 방식
    @param programs: 양보할 프로그램의 실행 파일 이름. 하나라도 켜져 있으면 양보합니다.
    """

    method: YieldMethod = DEFAULT_YIELD_METHOD
    programs: tuple[str, ...] = ()

    @property
    def yield_mode(self) -> OperatingMode:
        """양보하는 동안의 운영 모드."""
        return _MODE_BY_METHOD[self.method]

    def to_setting(self) -> dict[str, Any]:
        """settings 테이블에 적을 값으로 바꿉니다."""
        return {"method": self.method.value, "programs": list(self.programs)}


def unique_programs(names: Iterable[str]) -> tuple[str, ...]:
    """
    같은 프로그램을 두 번 적은 것을 걸러 냅니다. 먼저 적은 것을 남깁니다.

    @param names: 다듬은 이름들
    @returns 겹치지 않는 이름들
    """
    seen: set[str] = set()
    unique: list[str] = []
    for name in names:
        key = program_key(name)
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return tuple(unique)


def parse_yield_policy(value: object) -> YieldPolicy:
    """
    저장된 값을 양보하는 규칙으로 풉니다. 모양이 다른 것은 버립니다.

    @param value: settings 테이블에서 읽은 값
    @returns 양보하는 규칙. 값이 없으면 기본 방식에 빈 목록
    """
    if not isinstance(value, dict):
        return YieldPolicy()

    # 방식: 모르는 값이면 기본 방식으로 봅니다.
    stored_method = value.get("method")
    method = DEFAULT_YIELD_METHOD
    if isinstance(stored_method, str) and stored_method in YieldMethod:
        method = YieldMethod(stored_method)

    # 프로그램: 이름으로 쓸 수 없는 것은 버립니다.
    stored_programs = value.get("programs")
    names: list[str] = []
    if isinstance(stored_programs, list):
        for item in stored_programs:
            name = normalize_program_name(item) if isinstance(item, str) else None
            if name is not None:
                names.append(name)
    programs = unique_programs(names)[:MAX_YIELD_PROGRAMS]
    return YieldPolicy(method=method, programs=programs)


def find_yield_program(policy: YieldPolicy, running_names: Iterable[str]) -> str | None:
    """
    켜져 있는 프로그램 가운데 양보할 프로그램을 찾습니다.

    @param policy: 양보하는 규칙
    @param running_names: 켜져 있는 프로그램의 실행 파일 이름들
    @returns 목록에 적힌 이름(먼저 적힌 것). 켜져 있는 것이 없으면 None
    """
    if not policy.programs:
        return None
    running_keys = {program_key(name) for name in running_names}
    for program in policy.programs:
        if program_key(program) in running_keys:
            return program
    return None
