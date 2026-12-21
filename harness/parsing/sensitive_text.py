"""
@file sensitive_text.py
@description 출력 해석(HRN-PARSE) — 문장에 소리 내어 읽으면 안 되는 민감한 값(비밀번호, 인증번호, 토큰)이 들어 있는지 가려냅니다(VR-15).
@module harness.parsing.sensitive_text

민감한 값은 화면에만 보이고 소리로는 나가지 않습니다. 여기서는 값을 두 가지 길로 찾습니다.
"비밀번호는 ○○"처럼 이름표 뒤에 바로 오는 값과, 이름표가 없어도 모양만으로 알 수 있는 값
(접근 토큰, 긴 무작위 글자열, 주민등록번호, 카드 번호)입니다. 한글로 풀어 쓴 값("일이삼사")이나
이름표와 떨어진 문장에 홀로 있는 짧은 값은 가려내지 못합니다.

같은 모양을 PC 밖으로 나가는 값(검색어, 주소)에도 씁니다. 읽은 웹 페이지가 시켜서 키나 비밀번호가
검색어나 주소에 실려 나가는 일을 막습니다. 이때는 긴 무작위 글자열을 보지 않습니다. 문서 주소나
영상 주소에 흔해서, 그것까지 막으면 멀쩡한 주소를 열지 못합니다.
"""

import re
from urllib.parse import unquote, unquote_plus

# 어차피 읽지 않는 것(코드 블록, 인터넷 주소)은 보지 않습니다. 재설정 주소 같은 것이 값으로 잡히지 않게 합니다.
_NEVER_READ = re.compile(r"```.*?(?:```|\Z)|(?:https?://|www\.)\S+", re.DOTALL | re.IGNORECASE)

# 이름표와 값 사이에 올 수 있는 것: 조사, 빈칸, 쌍점이나 등호, 따옴표와 꾸밈 기호.
_JOINT = r"(?:[은는이가도을를])?\s*(?:(?:is|was)\s+)?[:=]?[\s\"'`*(\[]*"
# 값 뒤에 붙으면 값이 아니라 수량이나 날짜인 낱말("2024년", "1500개").
_NOT_A_UNIT = r"(?!\s*(?:년|월|일|시|분|초|개|번|자리|글자|자|회|명|원|건))"
_VALUE_CHARS = r"[A-Za-z0-9!@#$%^&*_+\-=~?.]"

# 짧은 값도 민감한 이름표: 비밀번호와 한 번 쓰는 번호.
_SHORT_VALUE_LABEL = (
    r"(?:비밀\s*번호|비번|암호|패스워드|인증\s*번호|인증\s*코드|보안\s*코드|승인\s*번호"
    r"|일회용\s*번호|OTP|PIN|핀\s*번호|CVC|CVV|카드\s*번호|주민\s*(?:등록)?\s*번호"
    r"|password|passcode|passwd)"
)
# 긴 값일 때만 민감한 이름표: 토큰과 키. "토큰 예산은 1500" 같은 말은 읽습니다.
_KEY_LABEL = r"(?:토큰|시크릿|API\s*키|액세스\s*키|비밀\s*키|token|secret|api[ _-]?key)"

_LABELED_SHORT = re.compile(
    rf"{_SHORT_VALUE_LABEL}{_JOINT}{_VALUE_CHARS}{{4,}}+{_NOT_A_UNIT}", re.IGNORECASE
)
_LABELED_KEY = re.compile(rf"{_KEY_LABEL}{_JOINT}{_VALUE_CHARS}{{8,}}+", re.IGNORECASE)

# 이름표가 없어도 모양으로 아는 값.
_KNOWN_SHAPES = re.compile(
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"  # JWT
    r"|(?<![A-Za-z0-9])(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"  # 서비스 API 키
    r"|(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}"
    r"|(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}"
    r"|(?<![A-Za-z0-9])AIza[A-Za-z0-9_-]{30,}"
    r"|(?<!\d)\d{6}\s?-\s?[1-4]\d{6}(?!\d)"  # 주민등록번호
    r"|(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)"  # 카드 번호
)
# 긴 무작위 글자열의 후보. 대문자, 소문자, 숫자가 다 섞였거나 16진수뿐이면 값으로 봅니다.
_LONG_RUN = re.compile(r"(?<![A-Za-z0-9_\-+/=])[A-Za-z0-9_\-+/=]{24,}(?![A-Za-z0-9_\-+/=])")
_HEX_ONLY = re.compile(r"[0-9a-fA-F]{32,}")


def _is_random_looking(run: str) -> bool:
    """글자열이 무작위로 만든 값처럼 보이는지 가립니다. 파일 이름 같은 것은 값으로 보지 않습니다."""
    if _HEX_ONLY.fullmatch(run) is not None:
        return any(letter.isdigit() for letter in run) and any(letter.isalpha() for letter in run)
    has_upper = any(letter.isupper() for letter in run)
    has_lower = any(letter.islower() for letter in run)
    has_digit = any(letter.isdigit() for letter in run)
    return has_upper and has_lower and has_digit


def has_sensitive_value(text: str) -> bool:
    """
    문장에 소리 내어 읽으면 안 되는 민감한 값이 있는지 봅니다.

    @param text: 답의 문장 하나(마크다운이 섞여 있을 수 있음)
    @returns: 비밀번호, 인증번호, 토큰 같은 값이 들어 있으면 True
    """
    readable = _NEVER_READ.sub(" ", text)

    # 1) 이름표 뒤에 바로 오는 값.
    if _LABELED_SHORT.search(readable) is not None:
        return True
    if _LABELED_KEY.search(readable) is not None:
        return True

    # 2) 모양으로 아는 값과 긴 무작위 글자열.
    if _KNOWN_SHAPES.search(readable) is not None:
        return True
    return any(_is_random_looking(run) for run in _LONG_RUN.findall(readable))


# 주소로 보이는 값의 첫머리.
_ADDRESS_START = re.compile(r"\s*(?:https?://|www\.)", re.IGNORECASE)


def has_outbound_secret(text: str) -> bool:
    """
    PC 밖으로 나가는 값(검색어, 주소)에 비밀 값이 들어 있는지 봅니다.

    모양으로 아는 값(접근 토큰, 서비스 키, 주민등록번호, 카드 번호)은 어디에 있든 찾습니다. 주소에 퍼센트로
    적어 숨긴 것도 풀어서 봅니다. "비밀번호는 ○○"처럼 이름표 뒤에 오는 값은 주소가 아닌 글에서만 찾습니다
    (주소의 `token=` 같은 인자는 내려받기 주소에 흔합니다).

    @param text: 나가는 값 하나
    @returns: 비밀 값으로 보이는 글이 들어 있으면 True
    """
    # 1) 적힌 그대로와, 주소에 쓰는 표기를 푼 것을 함께 봅니다.
    forms = {text, unquote(text), unquote_plus(text)}
    if any(_KNOWN_SHAPES.search(form) is not None for form in forms):
        return True

    # 2) 주소가 아닌 글이면 이름표 뒤의 값도 봅니다.
    if _ADDRESS_START.match(text) is not None:
        return False
    return _LABELED_SHORT.search(text) is not None or _LABELED_KEY.search(text) is not None
