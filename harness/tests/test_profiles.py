"""
@file test_profiles.py
@description 저장소의 프로필, 실행 명세, 지시문 조각이 모두 읽히고 예산에 맞는지 확인합니다.
@module harness.tests.test_profiles
"""

from pathlib import Path

import pytest

from harness.context.tokens import HeuristicTokenCounter
from harness.engines.profile import GenerationDefaults, SystemRoleMode, ToolDelivery
from harness.engines.profile_loader import (
    ProfileError,
    list_profile_ids,
    load_profile,
    load_profile_or_default,
    load_spec,
    resolve_profile_path,
)
from harness.prompts.loader import PromptError, build_system_prompt, load_piece

_SLOTS = ("chat_main", "chat_fast")


def test_every_profile_in_repository_loads() -> None:
    profile_ids = list_profile_ids()

    assert {"default", "gemma-4", "qwen-3.8"} <= set(profile_ids)
    for profile_id in profile_ids:
        assert load_profile(profile_id).id == profile_id


def test_default_profile_talks_without_tools() -> None:
    profile = load_profile("default")

    assert profile.tool_delivery is ToolDelivery.NONE
    assert not profile.supports_tools
    assert profile.system_role is SystemRoleMode.NATIVE


def test_unknown_model_falls_back_to_default_profile() -> None:
    assert load_profile_or_default(None).id == "default"
    assert load_profile_or_default("no-such-model").id == "default"
    assert load_profile_or_default("gemma-4").id == "gemma-4"


@pytest.mark.parametrize("slot", _SLOTS)
def test_spec_loads_and_system_prompt_fits_budget(slot: str) -> None:
    spec = load_spec(slot)
    counter = HeuristicTokenCounter()

    for profile_id in list_profile_ids():
        prompt = build_system_prompt(spec, load_profile(profile_id))

        assert counter.count(prompt.text) <= spec.context.system
        assert [name for name, _ in prompt.pieces] == list(spec.prompt_pieces)


@pytest.mark.parametrize("slot", _SLOTS)
def test_spec_budget_fits_operating_context(slot: str) -> None:
    spec = load_spec(slot)

    assert spec.context.total <= load_profile("gemma-4").context.operating


def test_model_spec_is_preferred_over_default_spec(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    pieces = '[prompt_pieces]\nidentity = "v1"\n'
    (specs / "chat_main.toml").write_text(
        f'slot = "chat_main"\nversion = 1\n{pieces}', encoding="utf-8"
    )
    (specs / "chat_main.gemma-4.toml").write_text(
        f'slot = "chat_main"\nversion = 7\nprofile = "gemma-4"\n{pieces}', encoding="utf-8"
    )

    assert load_spec("chat_main", "gemma-4", tmp_path).version == 7
    assert load_spec("chat_main", "qwen-3.8", tmp_path).version == 1


def test_broken_profile_reports_file_name(tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "broken.toml").write_text('id = "broken"\ndisplay_name = "x"\n', encoding="utf-8")
    (models / "typo.toml").write_text(
        'id = "typo"\ndisplay_name = "x"\nsystem_rol = "native"\n[context]\nmaximum = 1\noperating = 1\n',
        encoding="utf-8",
    )

    with pytest.raises(ProfileError, match=r"broken\.toml"):
        load_profile("broken", tmp_path)
    with pytest.raises(ProfileError, match=r"typo\.toml"):
        load_profile("typo", tmp_path)
    with pytest.raises(ProfileError, match="파일이 없습니다"):
        load_profile("missing", tmp_path)


def test_profile_file_name_must_match_id(tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "one.toml").write_text(
        'id = "two"\ndisplay_name = "x"\n[context]\nmaximum = 8\noperating = 8\n', encoding="utf-8"
    )

    with pytest.raises(ProfileError, match="파일 이름과 다릅니다"):
        load_profile("one", tmp_path)


def test_override_path_cannot_leave_profiles_directory(tmp_path: Path) -> None:
    with pytest.raises(ProfileError):
        resolve_profile_path("../secrets.md", tmp_path)

    assert resolve_profile_path("overrides/tool_rules.md", tmp_path).is_relative_to(
        tmp_path.resolve()
    )


def test_missing_prompt_piece_is_reported() -> None:
    with pytest.raises(PromptError):
        load_piece("identity", "v999")
    with pytest.raises(PromptError):
        load_piece("../identity", "v1")


def test_spec_generation_overrides_only_given_values() -> None:
    profile_defaults = GenerationDefaults(temperature=1.0, top_k=64, stop=("<end>",))
    override = GenerationDefaults(max_tokens=4000, temperature=0.5)

    merged = profile_defaults.merged_with(override)

    assert merged.temperature == 0.5
    assert merged.top_k == 64
    assert merged.max_tokens == 4000
    assert merged.stop == ("<end>",)
