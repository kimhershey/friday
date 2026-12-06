"""
@file test_yield_policy.py
@description GPU를 양보할 프로그램의 이름을 다듬고, 켜져 있는 프로그램과 견주는 규칙을 확인합니다(NF-03).
@module shared.tests.test_yield_policy
"""

import pytest

from shared.domain.operating_mode import OperatingMode
from shared.domain.yield_policy import (
    MAX_YIELD_PROGRAMS,
    YieldMethod,
    YieldPolicy,
    find_yield_program,
    normalize_program_name,
    parse_yield_policy,
    program_key,
    unique_programs,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("game.exe", "game.exe"),
        ("  Game.exe  ", "Game.exe"),
        ('"C:\\Program Files\\Studio\\Editor.exe"', "Editor.exe"),
        ("/usr/bin/blender", "blender"),
        ("영상 편집기.exe", "영상 편집기.exe"),
    ],
)
def test_typed_text_becomes_an_executable_name(text: str, expected: str) -> None:
    assert normalize_program_name(text) == expected


@pytest.mark.parametrize("text", ["", "   ", ".exe", "a" * 101, "what?.exe", "a|b", "C:\\Games\\"])
def test_text_that_cannot_be_a_name_is_refused(text: str) -> None:
    assert normalize_program_name(text) is None


def test_names_match_whatever_the_case_or_the_exe_ending() -> None:
    assert program_key("Game.EXE") == program_key("game")
    assert program_key("game.exe") != program_key("game2.exe")


def test_same_program_written_twice_is_kept_once() -> None:
    assert unique_programs(["Game.exe", "editor", "game", "EDITOR.EXE"]) == ("Game.exe", "editor")


def test_each_method_leads_to_its_own_mode() -> None:
    assert YieldPolicy(method=YieldMethod.SMALL_MODEL).yield_mode is OperatingMode.YIELD
    assert YieldPolicy(method=YieldMethod.UNLOAD).yield_mode is OperatingMode.MINIMAL


def test_stored_policy_round_trips() -> None:
    policy = YieldPolicy(method=YieldMethod.UNLOAD, programs=("game.exe", "editor.exe"))

    assert parse_yield_policy(policy.to_setting()) == policy


@pytest.mark.parametrize("value", [None, "yield", 3, [], {"method": 1, "programs": "game.exe"}])
def test_missing_or_broken_value_reads_as_the_default(value: object) -> None:
    assert parse_yield_policy(value) == YieldPolicy()


def test_broken_entries_are_dropped_from_a_stored_list() -> None:
    stored = {"method": "sideways", "programs": ["game.exe", 7, "bad?name", "GAME", "editor.exe"]}

    policy = parse_yield_policy(stored)

    assert policy.method is YieldMethod.SMALL_MODEL
    assert policy.programs == ("game.exe", "editor.exe")


def test_stored_list_is_cut_at_the_limit() -> None:
    stored = {"programs": [f"program{index}.exe" for index in range(MAX_YIELD_PROGRAMS + 5)]}

    assert len(parse_yield_policy(stored).programs) == MAX_YIELD_PROGRAMS


def test_running_program_on_the_list_is_found() -> None:
    policy = YieldPolicy(programs=("editor.exe", "game"))
    running = ["explorer.exe", "Game.exe", "chrome.exe"]

    assert find_yield_program(policy, running) == "game"


def test_first_listed_program_wins_when_several_run() -> None:
    policy = YieldPolicy(programs=("editor.exe", "game.exe"))

    assert find_yield_program(policy, ["game.exe", "EDITOR.EXE"]) == "editor.exe"


def test_nothing_is_found_when_no_listed_program_runs() -> None:
    assert find_yield_program(YieldPolicy(programs=("game.exe",)), ["explorer.exe"]) is None
    assert find_yield_program(YieldPolicy(), ["game.exe"]) is None
