"""
@file loader.py
@description 프롬프트(HRN-PROMPT-01) — 실행 명세가 고른 지시문 조각을 읽어 하나로 잇습니다.
@module harness.prompts.loader

조각의 순서는 실행 명세에 적힌 순서입니다. 프로필이 덮어쓰기 파일을 지정한 조각은
그 파일을 씁니다(모델별 도구 사용 규칙 등).
"""

import re
from dataclasses import dataclass
from pathlib import Path

from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import PROFILES_ROOT, resolve_profile_path
from harness.spec import RunSpec

PIECES_ROOT = Path(__file__).resolve().parent / "pieces"

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION_PATTERN = re.compile(r"^v[0-9]+$")
_PIECE_SEPARATOR = "\n\n"
_OVERRIDE_PREFIX = "override:"


class PromptError(Exception):
    """지시문 조각을 읽지 못했을 때의 오류."""


@dataclass(frozen=True)
class SystemPrompt:
    """
    지시문 조각을 이은 글.

    @param text: system 메시지의 앞부분이 되는 글
    @param pieces: 쓴 조각의 이름과 버전. 실행 기록에 남깁니다.
    """

    text: str
    pieces: tuple[tuple[str, str], ...]


def load_piece(name: str, version: str, root: Path = PIECES_ROOT) -> str:
    """
    지시문 조각 하나를 읽습니다.

    @param name: 조각 이름
    @param version: 버전("v1" 꼴)
    @param root: 조각 디렉터리
    """
    if not _NAME_PATTERN.fullmatch(name) or not _VERSION_PATTERN.fullmatch(version):
        raise PromptError(f"지시문 조각의 이름이나 버전이 규칙에 맞지 않습니다: {name} {version}")

    path = root / f"{name}.{version}.md"
    if not path.is_file():
        raise PromptError(f"지시문 조각이 없습니다: {path.name}")
    return path.read_text(encoding="utf-8").strip()


def build_system_prompt(
    spec: RunSpec,
    profile: ModelProfile,
    *,
    pieces_root: Path = PIECES_ROOT,
    profiles_root: Path = PROFILES_ROOT,
) -> SystemPrompt:
    """
    실행 명세가 고른 조각을 순서대로 이어 지시문을 만듭니다.

    @param spec: 자리별 실행 명세
    @param profile: 모델 프로필. 덮어쓰기 파일이 있으면 그 조각을 대신 씁니다.
    @param pieces_root: 조각 디렉터리
    @param profiles_root: 프로필 디렉터리(덮어쓰기 파일의 기준)
    """
    texts: list[str] = []
    used: list[tuple[str, str]] = []

    for name, version in spec.prompt_pieces.items():
        override = profile.overrides.prompt_pieces.get(name)

        # 프로필이 지정한 파일이 있으면 그 파일을 씁니다.
        if override is not None:
            path = resolve_profile_path(override, profiles_root)
            if not path.is_file():
                raise PromptError(f"프로필이 지정한 지시문 조각이 없습니다: {override}")
            texts.append(path.read_text(encoding="utf-8").strip())
            used.append((name, f"{_OVERRIDE_PREFIX}{override}"))
            continue

        texts.append(load_piece(name, version, pieces_root))
        used.append((name, version))

    return SystemPrompt(text=_PIECE_SEPARATOR.join(texts), pieces=tuple(used))
