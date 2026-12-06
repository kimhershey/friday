"""
@file test_procedures.py
@description 저장한 절차(AG-07)의 이름을 다듬고 견주는 규칙을 확인합니다.
@module shared.tests.test_procedures
"""

import unicodedata

from shared.domain.procedures import (
    clean_procedure_name,
    clean_procedure_steps,
    match_procedure_names,
    procedure_key,
)

_NAMES = ["퇴근 모드", "퇴근길 음악", "아침 뉴스 요약", "Backup Photos"]


def test_a_name_is_tidied_but_keeps_its_look() -> None:
    decomposed = unicodedata.normalize("NFD", "퇴근  모드")

    assert clean_procedure_name(f"  {decomposed}\n") == "퇴근 모드"


def test_names_that_differ_in_blanks_or_case_are_the_same() -> None:
    assert procedure_key("퇴근 모드") == procedure_key("퇴근모드")
    assert procedure_key("Backup Photos") == procedure_key(" backup  photos ")
    assert procedure_key("퇴근 모드") != procedure_key("출근 모드")


def test_steps_are_tidied_and_empty_ones_dropped() -> None:
    steps = clean_procedure_steps(["  크롬을\n닫는다 ", "", "   ", "PC를  잠근다"])

    assert steps == ["크롬을 닫는다", "PC를 잠근다"]


def test_the_exact_name_wins_over_names_that_only_hold_it() -> None:
    names = ["퇴근", *_NAMES]

    assert match_procedure_names(names, "퇴근") == ["퇴근"]
    assert match_procedure_names(_NAMES, "퇴근모드") == ["퇴근 모드"]


def test_a_spoken_line_that_holds_the_name_finds_it() -> None:
    assert match_procedure_names(_NAMES, "퇴근 모드 실행해 줘") == ["퇴근 모드"]
    assert match_procedure_names(_NAMES, "backup photos") == ["Backup Photos"]


def test_a_part_of_a_name_can_match_several() -> None:
    assert match_procedure_names(_NAMES, "퇴근") == ["퇴근 모드", "퇴근길 음악"]
    assert match_procedure_names(_NAMES, "뉴스") == ["아침 뉴스 요약"]


def test_nothing_matches_an_unknown_or_empty_name() -> None:
    assert match_procedure_names(_NAMES, "주말 정리") == []
    assert match_procedure_names(_NAMES, "   ") == []
