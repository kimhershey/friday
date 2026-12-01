"""
@file profile_loader.py
@description 엔진 어댑터(HRN-ENG-06) — 프로필과 실행 명세 파일을 읽고 검증합니다.
@module harness.engines.profile_loader

파일은 저장소의 `profiles/` 아래에 있고 Git으로 버전을 관리합니다. 읽기에 실패하면
어느 파일의 어느 항목이 틀렸는지 알려 주는 오류를 냅니다.
"""

import tomllib
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from harness.engines.profile import ModelProfile
from harness.spec import RunSpec
from shared.config.paths import PROJECT_ROOT

PROFILES_ROOT = PROJECT_ROOT / "profiles"
DEFAULT_PROFILE_ID = "default"

_MODELS_DIRECTORY = "models"
_SPECS_DIRECTORY = "specs"


class ProfileError(Exception):
    """프로필이나 실행 명세 파일을 읽지 못했을 때의 오류."""


def _read_toml(path: Path) -> dict[str, Any]:
    """TOML 파일 하나를 읽습니다."""
    if not path.is_file():
        raise ProfileError(f"파일이 없습니다: {path.name}")
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise ProfileError(f"{path.name}을 읽을 수 없습니다: {error}") from error


def resolve_profile_path(relative: str, root: Path = PROFILES_ROOT) -> Path:
    """
    프로필이 가리킨 상대 경로를 실제 위치로 바꿉니다. `profiles/` 밖은 가리킬 수 없습니다.

    @param relative: `profiles/` 기준의 상대 경로
    @param root: 프로필 디렉터리
    """
    resolved_root = root.resolve()
    target = (resolved_root / relative).resolve()
    if not target.is_relative_to(resolved_root):
        raise ProfileError(f"profiles 디렉터리 밖을 가리키는 경로입니다: {relative}")
    return target


def load_profile(profile_id: str, root: Path = PROFILES_ROOT) -> ModelProfile:
    """
    모델 프로필 하나를 읽습니다.

    @param profile_id: 프로필 이름(파일 이름에서 확장자를 뺀 것)
    @param root: 프로필 디렉터리
    """
    path = root / _MODELS_DIRECTORY / f"{profile_id}.toml"
    data = _read_toml(path)
    try:
        profile = ModelProfile.model_validate(data)
    except ValidationError as error:
        raise ProfileError(f"{path.name}의 내용이 맞지 않습니다: {error}") from error

    # 파일 이름과 안의 이름이 다르면 등록부가 엉뚱한 프로필을 가리키게 됩니다.
    if profile.id != profile_id:
        raise ProfileError(f"{path.name}의 id가 파일 이름과 다릅니다: {profile.id}")
    return profile


def list_profile_ids(root: Path = PROFILES_ROOT) -> list[str]:
    """
    등록된 프로필의 이름을 모두 내줍니다.

    @param root: 프로필 디렉터리
    """
    directory = root / _MODELS_DIRECTORY
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.toml"))


def load_profile_or_default(profile_id: str | None, root: Path = PROFILES_ROOT) -> ModelProfile:
    """
    프로필을 읽되, 이름이 없거나 파일이 없으면 기본 프로필을 내줍니다.

    프로필이 없는 모델은 내장 템플릿으로 대화만 하고, 도구 호출은 검증 뒤에 켭니다.

    @param profile_id: 프로필 이름. 연결된 프로필이 없으면 None
    @param root: 프로필 디렉터리
    """
    if profile_id is not None and profile_id in list_profile_ids(root):
        return load_profile(profile_id, root)
    return load_profile(DEFAULT_PROFILE_ID, root)


def load_spec(slot: str, profile_id: str | None = None, root: Path = PROFILES_ROOT) -> RunSpec:
    """
    자리의 실행 명세를 읽습니다. 모델용 명세(`<자리>.<프로필>.toml`)가 있으면 그것을,
    없으면 기본 명세(`<자리>.toml`)를 씁니다.

    @param slot: 자리 이름
    @param profile_id: 자리에 꽂힌 모델의 프로필 이름
    @param root: 프로필 디렉터리
    """
    directory = root / _SPECS_DIRECTORY
    path = directory / f"{slot}.toml"
    if profile_id is not None:
        model_path = directory / f"{slot}.{profile_id}.toml"
        if model_path.is_file():
            path = model_path

    data = _read_toml(path)
    try:
        spec = RunSpec.model_validate(data)
    except ValidationError as error:
        raise ProfileError(f"{path.name}의 내용이 맞지 않습니다: {error}") from error

    if spec.slot != slot:
        raise ProfileError(f"{path.name}의 slot이 파일 이름과 다릅니다: {spec.slot}")
    return spec
