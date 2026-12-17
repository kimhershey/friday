"""
@file app_names.py
@description PC 제어와 조회(HST-CTL-02) — 말한 프로그램 이름을 설치 목록이나 실행 중인 프로그램의 이름과 맞춥니다(PC-01).
@module agent.control.app_names

모델이 정확한 이름을 맞히게 하지 않습니다. "크롬", "한글" 같은 한국어 별칭을 알고,
이름이 같은 것, 그 말로 시작하는 것, 그 말이 든 것, 그 말이 줄임말인 것의 순서로 가장 잘 맞는 것을 고릅니다.
가장 잘 맞는 것이 여럿이면 고르지 않고 모두 내주어, 어느 것인지 사용자에게 묻게 합니다.

줄임말("배그", "이리", "디코", "옵치")은 표에 적어 두지 않고, 설치된 이름(과 별칭)에서 찾습니다. 줄임말의
음절이 이름의 음절에 차례대로 들어 있고 첫 음절이 같으면 그 이름의 줄임말로 봅니다(배틀그라운드 → 배그,
이터널 리턴 → 이리). 뒤 음절의 첫소리를 받침으로 붙인 꼴도 봅니다(오버워치 → 옵치). 영어 이름으로 설치된
프로그램("League of Legends")의 한국어 줄임말("롤")은 글자로 맞출 수 없어, 모델이 적어 준 정식 이름으로
다시 찾습니다(backend의 open_program, other_names).
"""

import re
import unicodedata
from collections.abc import Sequence

# 한국어로 부르는 이름과, 그 프로그램을 찾을 때 쓰는 말(앞의 것이 더 정확한 이름).
# 찾는 말은 설치 목록의 이름과도, 실행 파일의 이름과도 견줍니다.
_ALIASES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("크롬", "구글 크롬"), ("google chrome", "chrome")),
    (("엣지", "마이크로소프트 엣지"), ("microsoft edge", "msedge", "edge")),
    (("파이어폭스",), ("firefox",)),
    (("웨일", "네이버 웨일"), ("naver whale", "whale")),
    (("한글", "한컴 한글", "아래아한글", "한컴오피스 한글"), ("한글", "hwp")),
    (("한셀",), ("한셀", "hcell")),
    (("한쇼",), ("한쇼", "hshow")),
    (("워드", "엠에스 워드"), ("word", "winword")),
    (("엑셀",), ("excel",)),
    (("파워포인트", "피피티"), ("powerpoint", "powerpnt")),
    (("아웃룩",), ("outlook",)),
    (("원노트",), ("onenote",)),
    (("메모장",), ("메모장", "notepad")),
    (("계산기",), ("계산기", "calculator", "calc")),
    (("그림판",), ("그림판", "paint", "mspaint")),
    (
        ("탐색기", "파일 탐색기", "내 컴퓨터", "내 피시"),
        ("파일 탐색기", "file explorer", "explorer"),
    ),
    (("설정", "윈도우 설정"), ("설정", "settings", "systemsettings")),
    (("작업 관리자",), ("작업 관리자", "task manager", "taskmgr")),
    (("명령 프롬프트", "씨엠디"), ("명령 프롬프트", "command prompt", "cmd")),
    (("파워셸", "파워쉘"), ("windows powershell", "powershell")),
    (("터미널", "윈도우 터미널"), ("터미널", "terminal", "windowsterminal")),
    (("캡처 도구",), ("캡처 도구", "snipping tool", "snippingtool")),
    (("사진",), ("사진", "photos")),
    (("카메라",), ("카메라", "camera")),
    (("스토어", "마이크로소프트 스토어"), ("microsoft store", "store")),
    (("카카오톡",), ("카카오톡", "kakaotalk")),
    (("디스코드",), ("discord",)),
    (("슬랙",), ("slack",)),
    (("줌",), ("zoom",)),
    (("팀즈",), ("microsoft teams", "teams")),
    (("노션",), ("notion",)),
    (("스팀",), ("steam",)),
    (("배틀넷",), ("battle.net",)),
    (("에픽", "에픽게임즈", "에픽 게임즈"), ("epic games launcher", "epic games")),
    (("스토브",), ("stove",)),
    (("라이엇", "라이엇 클라이언트"), ("라이엇 클라이언트", "riot client")),
    # 영어 이름으로 설치되는 게임의 한국어 이름. 줄임말("배그", "옵치", "로아")은 적지 않습니다. 이 이름에서
    # 줄임말로 찾습니다(`abbreviates`). "롤"은 줄임말이 아니라 LoL을 읽은 이름이라 적어 둡니다.
    (("롤", "리그 오브 레전드"), ("league of legends",)),
    (("롤토체스", "전략적 팀 전투"), ("teamfight tactics",)),
    (("발로란트",), ("valorant",)),
    (("로스트아크",), ("lost ark", "로스트아크")),
    (("배틀그라운드", "펍지"), ("pubg", "battlegrounds")),
    (("메이플스토리",), ("메이플스토리", "maplestory")),
    (("이터널 리턴",), ("이터널 리턴", "eternal return")),
    (("오버워치",), ("overwatch",)),
    (("스타크래프트",), ("starcraft",)),
    (("마인크래프트",), ("minecraft",)),
    (("넷플릭스",), ("넷플릭스", "netflix")),
    (("스포티파이",), ("spotify",)),
    (("유튜브 뮤직",), ("youtube music",)),
    (("브이에스 코드", "비주얼 스튜디오 코드"), ("visual studio code", "code")),
    (("비주얼 스튜디오",), ("visual studio",)),
    (("포토샵",), ("photoshop",)),
    (("프리미어", "프리미어 프로"), ("premiere pro", "premiere")),
    (("일러스트레이터",), ("illustrator",)),
    (("오비에스",), ("obs studio", "obs64", "obs")),
    (("브이엘씨",), ("vlc media player", "vlc")),
    (("곰플레이어",), ("곰플레이어", "gom player", "gom")),
    (("팟플레이어",), ("팟플레이어", "potplayer")),
)

_NOT_NAME_LETTERS = re.compile(r"[^0-9a-z가-힣]+")
# 프로그램을 부를 때 덧붙이는 말. 이름을 견줄 때는 뺍니다.
_FILLER_WORDS = frozenset({"프로그램", "앱", "어플", "어플리케이션", "애플리케이션", "창"})
_EXECUTABLE_SUFFIX = ".exe"

# 맞는 정도: 이름이 같음, 그 말로 시작하거나 한 낱말이 같음, 그 말이 들어 있음, 그 말이 줄임말임.
_SAME, _STARTS, _HOLDS, _ABBREVIATES = 0, 1, 2, 3

# 한글 음절의 짜임(첫소리 19, 가운뎃소리 21, 끝소리 28).
_HANGUL_FIRST, _HANGUL_LAST = 0xAC00, 0xD7A3
_MEDIALS, _FINALS = 21, 28
# 첫소리의 차례마다 같은 소리의 받침 차례. 받침이 될 수 없는 첫소리(ㄸ, ㅃ, ㅉ)는 None.
_INITIAL_AS_FINAL: tuple[int | None, ...] = (
    1,
    2,
    4,
    7,
    None,
    8,
    16,
    17,
    None,
    19,
    20,
    21,
    22,
    None,
    23,
    24,
    25,
    26,
    27,
)
# 줄임말로 보는 가장 짧은 길이(음절). 한 음절은 줄임말로 맞추지 않습니다(너무 많이 맞음).
_MIN_ABBREVIATION = 2


def _words(text: str) -> list[str]:
    """이름을 견주기 좋게 낱말로 나눕니다(자모 합치기, 소문자, 기호 빼기)."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return [word for word in _NOT_NAME_LETTERS.sub(" ", folded).split() if word]


def fold_name(text: str) -> str:
    """
    이름을 견주기 좋게 한 덩어리로 줄입니다. 띄어쓰기와 기호, 실행 파일의 확장자는 보지 않습니다.

    @param text: 프로그램의 이름이나 실행 파일의 이름
    @returns: 소문자와 숫자, 한글만 남긴 글
    """
    cleaned = text.strip()
    if cleaned.casefold().endswith(_EXECUTABLE_SUFFIX):
        cleaned = cleaned[: -len(_EXECUTABLE_SUFFIX)]
    return "".join(_words(cleaned))


def _syllable(character: str) -> tuple[int, int, int] | None:
    """한글 음절을 첫소리, 가운뎃소리, 끝소리의 차례로 나눕니다. 한글 음절이 아니면 None."""
    code = ord(character)
    if not _HANGUL_FIRST <= code <= _HANGUL_LAST:
        return None
    index = code - _HANGUL_FIRST
    return index // (_MEDIALS * _FINALS), (index // _FINALS) % _MEDIALS, index % _FINALS


def _fits_at(short: str, full: str, position: int) -> bool:
    """
    줄임말의 한 음절이 이름의 그 자리 음절과 맞는지 봅니다.

    같은 음절이거나, 이름의 음절에 다음 음절의 첫소리를 받침으로 붙인 음절이면 맞습니다(오+버 → 옵).
    """
    if short == full[position]:
        return True
    parts, there = _syllable(short), _syllable(full[position])
    if parts is None or there is None or position + 1 >= len(full):
        return False
    following = _syllable(full[position + 1])
    if following is None or there[2] != 0 or parts[:2] != there[:2]:
        return False
    return parts[2] != 0 and _INITIAL_AS_FINAL[following[0]] == parts[2]


def abbreviates(short: str, full: str) -> bool:
    """
    짧은 말이 긴 이름의 한국어 줄임말인지 봅니다. 둘 다 `fold_name`으로 줄인 글을 받습니다.

    줄임말의 음절이 이름의 음절에 차례대로 들어 있고, 첫 음절은 이름의 첫 음절이어야 합니다
    (배틀그라운드 → 배그, 카카오톡 → 카톡, 오버워치 → 옵치). 한글이 아닌 글자가 든 말은 보지 않습니다.

    @param short: 사용자가 말한 이름
    @param full: 견줄 이름
    @returns: 줄임말이면 True
    """
    if len(short) < _MIN_ABBREVIATION or any(_syllable(letter) is None for letter in short):
        return False
    syllables = "".join(letter for letter in full if _syllable(letter) is not None)
    if len(syllables) <= len(short) or not _fits_at(short[0], syllables, 0):
        return False

    def rest_fits(index: int, start: int) -> bool:
        if index == len(short):
            return True
        return any(
            _fits_at(short[index], syllables, position) and rest_fits(index + 1, position + 1)
            for position in range(start, len(syllables))
        )

    return rest_fits(1, 1)


def _build_alias_keys() -> dict[str, tuple[str, ...]]:
    """부르는 이름마다 찾을 말을 묶어 둡니다. 찾는 말 자체("chrome")로 불러도 같은 묶음을 씁니다."""
    table: dict[str, tuple[str, ...]] = {}
    for spoken_forms, keys in _ALIASES:
        folded_keys = tuple(fold_name(key) for key in keys)
        for form in (*spoken_forms, *keys):
            table.setdefault(fold_name(form), folded_keys)
    return table


_ALIAS_KEYS = _build_alias_keys()


def search_keys(spoken: str) -> tuple[str, ...]:
    """
    말한 이름으로 찾을 말을 만듭니다. 별칭이면 그 프로그램을 찾는 말들을, 아니면 말한 이름 그대로를 내줍니다.

    @param spoken: 사용자가 말했거나 모델이 적은 프로그램의 이름
    @returns: 찾을 말들(앞의 것이 더 정확). 이름이 비었으면 빈 묶음
    """
    words = [word for word in _words(spoken) if word not in _FILLER_WORDS]
    folded = "".join(words)
    if not folded:
        return ()
    aliased = _ALIAS_KEYS.get(folded, ())
    if aliased:
        # 말한 이름 그대로도 찾습니다. 별칭 표의 이름과 설치된 이름이 다를 수 있습니다.
        return (*aliased, folded) if folded not in aliased else aliased
    # 별칭의 줄임말("디코" → 디스코드, "배그" → 배틀그라운드)이면 그 별칭으로 찾는 말들도 씁니다.
    # 말한 이름 그대로를 앞에 두어, 같은 정도로 맞으면 말한 이름 그대로 맞는 것을 고릅니다.
    shortened = (
        key for form, keys in _ALIAS_KEYS.items() if abbreviates(folded, form) for key in keys
    )
    return tuple(dict.fromkeys((folded, *shortened)))


def _closeness(key: str, name: str) -> int | None:
    """찾는 말과 이름이 얼마나 맞는지 봅니다. 맞지 않으면 None."""
    folded = fold_name(name)
    if folded == key:
        return _SAME
    if folded.startswith(key) or key in _words(name):
        return _STARTS
    if key in folded:
        return _HOLDS
    if abbreviates(key, folded):
        return _ABBREVIATES
    return None


def best_matches(spoken: str, names: Sequence[str]) -> list[int]:
    """
    말한 이름에 가장 잘 맞는 이름들을 고릅니다.

    @param spoken: 사용자가 말했거나 모델이 적은 프로그램의 이름
    @param names: 견줄 이름들(설치 목록의 이름이나 실행 파일의 이름)
    @returns: 가장 잘 맞는 이름들의 자리(names의 차례). 하나면 그것으로 정하고, 여럿이면 물어야 합니다.
    """
    best: tuple[int, int] | None = None
    winners: list[int] = []
    seen: set[str] = set()
    keys = search_keys(spoken)
    for index, name in enumerate(names):
        # 1) 이 이름이 찾는 말들 가운데 무엇과 가장 잘 맞는지 봅니다.
        scores = [
            (closeness, key_index)
            for key_index, key in enumerate(keys)
            if (closeness := _closeness(key, name)) is not None
        ]
        if not scores:
            continue
        score = min(scores)
        # 2) 더 잘 맞는 것이 나오면 앞의 것들을 버리고, 같은 정도면 함께 둡니다.
        if best is None or score < best:
            best, winners, seen = score, [], set()
        if score != best:
            continue
        # 이름이 같은 항목(바로 가기가 둘인 프로그램)은 하나로 봅니다.
        folded = fold_name(name)
        if folded not in seen:
            seen.add(folded)
            winners.append(index)
    return winners
