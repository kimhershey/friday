"""
@file test_app_names.py
@description 말한 프로그램 이름을 설치 목록과 실행 중인 프로그램의 이름에 맞추는 규칙을 확인합니다(PC-01).
@module agent.tests.test_app_names
"""

import pytest

from agent.control.app_names import best_matches, fold_name, search_keys

_INSTALLED = [
    "Google Chrome",
    "Chrome Remote Desktop",
    "Microsoft Edge",
    "Word",
    "WordPad",
    "Excel",
    "PowerPoint",
    "한글 2024",
    "한컴 사전",
    "메모장",
    "계산기",
    "Visual Studio 2022",
    "Visual Studio Code",
    "Visual Studio Installer",
    "카카오톡",
    "Steam",
    "파일 탐색기",
    "설정",
]


def _found(spoken: str, names: list[str] = _INSTALLED) -> list[str]:
    return [names[index] for index in best_matches(spoken, names)]


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("크롬", "Google Chrome"),
        ("구글 크롬", "Google Chrome"),
        ("크롬 프로그램", "Google Chrome"),
        ("chrome", "Google Chrome"),
        ("엣지", "Microsoft Edge"),
        ("워드", "Word"),
        ("word", "Word"),
        ("엑셀", "Excel"),
        ("피피티", "PowerPoint"),
        ("한글", "한글 2024"),
        ("메모장", "메모장"),
        ("계산기 앱", "계산기"),
        ("카톡", "카카오톡"),
        ("스팀", "Steam"),
        ("탐색기", "파일 탐색기"),
        ("내 컴퓨터", "파일 탐색기"),
        ("비주얼 스튜디오 코드", "Visual Studio Code"),
        ("VISUAL  STUDIO-CODE", "Visual Studio Code"),
        ("워드패드", None),
        ("wordpad", "WordPad"),
        ("remote desktop", "Chrome Remote Desktop"),
    ],
)
def test_spoken_name_finds_the_installed_program(spoken: str, expected: str | None) -> None:
    assert _found(spoken) == ([expected] if expected is not None else [])


def test_several_equally_good_matches_are_all_returned() -> None:
    assert _found("비주얼 스튜디오") == [
        "Visual Studio 2022",
        "Visual Studio Code",
        "Visual Studio Installer",
    ]
    assert _found("studio") == [
        "Visual Studio 2022",
        "Visual Studio Code",
        "Visual Studio Installer",
    ]


def test_unknown_or_empty_names_find_nothing() -> None:
    assert _found("포토샵") == []
    assert _found("") == []
    assert _found("프로그램") == []


def test_same_name_listed_twice_counts_once() -> None:
    assert _found("크롬", ["Google Chrome", "google chrome", "Chrome Apps"]) == ["Google Chrome"]


def test_running_programs_are_matched_by_their_executable_names() -> None:
    processes = [
        "chrome.exe",
        "Code.exe",
        "WINWORD.EXE",
        "explorer.exe",
        "KakaoTalk.exe",
        "Hwp.exe",
    ]

    assert _found("크롬", processes) == ["chrome.exe"]
    assert _found("워드", processes) == ["WINWORD.EXE"]
    assert _found("비주얼 스튜디오 코드", processes) == ["Code.exe"]
    assert _found("카톡", processes) == ["KakaoTalk.exe"]
    assert _found("한글", processes) == ["Hwp.exe"]
    assert _found("탐색기", processes) == ["explorer.exe"]


def test_names_are_folded_for_comparison() -> None:
    assert fold_name(" Google  Chrome ") == "googlechrome"
    assert fold_name("WINWORD.EXE") == "winword"
    assert fold_name("Battle.net") == "battlenet"
    assert search_keys("크롬") == ("googlechrome", "chrome", "크롬")
    assert search_keys("메모장") == ("메모장", "notepad")
    assert search_keys("처음 듣는 이름") == ("처음듣는이름",)


_GAMES = [
    "League of Legends",
    "Teamfight Tactics",
    "Riot Client",
    "LOST ARK",
    "STOVE",
    "STOVE(NEW)",
    "PUBG: BATTLEGROUNDS",
    "메이플스토리",
    "이터널 리턴",
    "베리드 스타즈",
    "Discord",
]


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("롤", "League of Legends"),
        ("리그 오브 레전드", "League of Legends"),
        ("롤체", "Teamfight Tactics"),
        ("로아", "LOST ARK"),
        ("로스트아크", "LOST ARK"),
        ("배그", "PUBG: BATTLEGROUNDS"),
        ("메이플", "메이플스토리"),
        ("이리", "이터널 리턴"),
        ("스토브", "STOVE"),
        ("라이엇", "Riot Client"),
        ("디코", "Discord"),
    ],
)
def test_games_are_found_by_the_short_names_people_use(spoken: str, expected: str) -> None:
    assert _found(spoken, _GAMES) == [expected]
