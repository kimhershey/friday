"""
@file test_app_names.py
@description 말한 프로그램 이름을 설치 목록과 실행 중인 프로그램의 이름에 맞추는 규칙을 확인합니다(PC-01).
@module agent.tests.test_app_names
"""

import pytest

from agent.control.app_names import abbreviates, best_matches, fold_name, search_keys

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
    "Overwatch 2",
    "VALORANT",
    "Minecraft Launcher",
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
        ("옵치", "Overwatch 2"),
        ("발로", "VALORANT"),
        ("마크", "Minecraft Launcher"),
    ],
)
def test_games_are_found_by_the_short_names_people_use(spoken: str, expected: str) -> None:
    assert _found(spoken, _GAMES) == [expected]


@pytest.mark.parametrize(
    ("short", "full"),
    [
        ("배그", "배틀그라운드"),
        ("카톡", "카카오톡"),
        ("이리", "이터널리턴"),
        ("롤체", "롤토체스"),
        ("던파", "던전앤파이터"),
        ("블소", "블레이드앤소울"),
        # 뒤 음절의 첫소리를 받침으로 붙여 줄이기도 합니다(오+버 → 옵).
        ("옵치", "오버워치"),
    ],
)
def test_korean_abbreviations_are_recognized_without_a_table(short: str, full: str) -> None:
    assert abbreviates(short, full) is True


@pytest.mark.parametrize(
    ("short", "full"),
    [
        ("그배", "배틀그라운드"),  # 첫 음절이 다름
        ("배", "배틀그라운드"),  # 한 음절은 줄임말로 보지 않음
        ("카카오톡", "카카오톡"),  # 같은 말은 줄임말이 아님
        ("pubg", "pubgbattlegrounds"),  # 한글이 아님(영어는 이름이 들어 있는지로 찾음)
    ],
)
def test_other_names_are_not_abbreviations(short: str, full: str) -> None:
    assert abbreviates(short, full) is False


def test_installed_korean_programs_are_found_by_their_abbreviations() -> None:
    # 별칭 표에 없는 프로그램도 설치된 이름에서 줄임말로 찾습니다.
    installed = ["던전앤파이터", "블레이드앤소울", "서든어택", "카카오톡", "한컴 사전", "한글 2024"]

    assert _found("던파", installed) == ["던전앤파이터"]
    assert _found("블소", installed) == ["블레이드앤소울"]
    assert _found("서든", installed) == ["서든어택"]
    # 말한 이름 그대로 맞는 것이 있으면 그것을 고릅니다("한컴"을 한컴 한글의 줄임말로 보지 않음).
    assert _found("한컴", installed) == ["한컴 사전"]


def test_an_abbreviation_that_fits_several_programs_is_asked_about() -> None:
    # 둘 다 "던파"로 줄일 수 있으면 고르지 않고 모두 내주어 사용자에게 묻게 합니다.
    assert _found("던파", ["던전앤파이터", "던전 파티"]) == ["던전앤파이터", "던전 파티"]
