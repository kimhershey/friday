"""
@file scan.py
@description 개인정보 검사(CMN-PRIV-01) — 글에서 비밀 값, 계정 정보, 이메일 주소, 전화번호, 주소, 등록한 문구를 찾아 가립니다(TR-12).
@module shared.privacy.scan

백엔드는 내보내기 전의 미리 보기에, 작업 실행기는 묶음을 만들 때 같은 검사를 씁니다.
찾은 자리는 종류를 적은 꼬리표("[전화번호 가림]")로 바꾸고, 원래의 글은 결과에 남기지 않습니다.
꼴로 찾는 검사라 놓치는 것이 있을 수 있으므로, 사용자가 가릴 문구를 따로 등록할 수 있습니다.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from shared.logging.redaction import find_registered_secrets

# 등록한 문구의 길이와 수의 한도.
MIN_PHRASE_CHARACTERS = 2
MAX_PHRASE_CHARACTERS = 200
MAX_PHRASES = 100


class MaskKind(StrEnum):
    """가린 것의 종류."""

    PHRASE = "phrase"  # 사용자가 등록한 문구
    SECRET = "secret"  # 토큰과 비밀번호  # noqa: S105
    EMAIL = "email"  # 이메일 주소
    PHONE = "phone"  # 전화번호
    ACCOUNT = "account"  # 계정 정보(아이디, 주민등록번호, 카드와 계좌 번호)
    ADDRESS = "address"  # 주소


# 묶음의 파일에 적히는 꼬리표. 학습 데이터에 들어가는 글이라 표시 언어를 따르지 않습니다.
MASK_LABELS: dict[MaskKind, str] = {
    MaskKind.PHRASE: "[등록한 문구 가림]",
    MaskKind.SECRET: "[비밀 값 가림]",
    MaskKind.EMAIL: "[이메일 가림]",
    MaskKind.PHONE: "[전화번호 가림]",
    MaskKind.ACCOUNT: "[계정 정보 가림]",
    MaskKind.ADDRESS: "[주소 가림]",
}

_SECRET_NAMES = r"password|passwd|pwd|secret|token|api[_-]?key|authorization"  # noqa: S105
_KOREAN_SECRET_NAMES = r"비밀\s?번호|비번|암호|토큰|인증\s?키|API\s?키"  # noqa: S105
_PARTICLE = r"(?:는|은|가|이|를|을)?"


@dataclass(frozen=True)
class _Rule:
    """
    꼴 하나. 묶음(group)이 0이 아니면 그 묶음만 가립니다("비밀번호는 " 뒤의 값처럼).

    @param kind: 찾는 것의 종류
    @param pattern: 찾는 꼴
    @param group: 가릴 묶음의 번호. 0이면 맞은 글 전체
    """

    kind: MaskKind
    pattern: re.Pattern[str]
    group: int = 0


# 앞에 놓인 꼴이 먼저 자리를 차지합니다. 겹치면 뒤의 것은 버립니다.
_RULES: tuple[_Rule, ...] = (
    # ── 토큰과 비밀번호 ──
    _Rule(MaskKind.SECRET, re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{8,})"), 1),
    _Rule(MaskKind.SECRET, re.compile(r"(?i)[a-z][a-z0-9+.-]*://[^/\s:@]+:([^@\s/]+)@"), 1),
    _Rule(
        MaskKind.SECRET,
        re.compile(rf"(?i)\b[\w-]*(?:{_SECRET_NAMES})[\w-]*[\"']?\s*[:=]\s*[\"']?([^\s\"',;&}}]+)"),
        1,
    ),
    _Rule(
        MaskKind.SECRET,
        re.compile(
            rf"(?i)(?:{_KOREAN_SECRET_NAMES}){_PARTICLE}\s*[:=]?\s*([A-Za-z0-9!@#$%^&*._~+/=-]{{4,}})"
        ),
        1,
    ),
    _Rule(MaskKind.SECRET, re.compile(r"\b(?:sk|pk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{16,}")),
    _Rule(MaskKind.SECRET, re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    _Rule(
        MaskKind.SECRET,
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ),
    # ── 이메일 주소 ──
    _Rule(MaskKind.EMAIL, re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")),
    # ── 전화번호: 휴대 전화, 국가 번호가 붙은 것, 지역 번호 ──
    _Rule(
        MaskKind.PHONE,
        re.compile(r"(?<![\d-])(?:\+82[- ]?1[016789]|01[016789])[- .]?\d{3,4}[- .]?\d{4}(?!\d)"),
    ),
    _Rule(
        MaskKind.PHONE,
        re.compile(r"(?<![\d-])0(?:2|[3-6][1-5]|70)[- .]\d{3,4}[- .]\d{4}(?!\d)"),
    ),
    # ── 계정 정보: 주민등록번호, 카드 번호, 계좌 번호, 아이디 ──
    _Rule(MaskKind.ACCOUNT, re.compile(r"(?<!\d)\d{6}[- ]?[1-4]\d{6}(?!\d)")),
    _Rule(MaskKind.ACCOUNT, re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)")),
    _Rule(
        MaskKind.ACCOUNT,
        re.compile(rf"계좌(?:\s?번호)?{_PARTICLE}\s*[:=]?\s*(\d[\d-]{{6,18}}\d)"),
        1,
    ),
    _Rule(
        MaskKind.ACCOUNT,
        re.compile(
            r"(?i)(?:아이디|계정\s?이름|계정|user\s?name|user\s?id|login\s?id|login|id)"
            r"\s*[:=]\s*([A-Za-z0-9._@-]{3,})"
        ),
        1,
    ),
    _Rule(MaskKind.ACCOUNT, re.compile(r"(?:아이디|계정)(?:는|은)\s+([A-Za-z0-9._@-]{4,})"), 1),
    # ── 주소: 도로명 주소와 지번 주소 ──
    _Rule(
        MaskKind.ADDRESS,
        re.compile(
            r"(?:[가-힣]{2,}(?:특별시|광역시|특별자치시|특별자치도|도)\s+)?"
            r"[가-힣]{2,}(?:시|군|구)\s+(?:[가-힣]{2,}(?:구|읍|면)\s+)?"
            r"[가-힣0-9]{2,}(?:로|길)\s?\d+(?:-\d+)?(?:번길\s?\d+)?"
            r"(?:\s+\d+동)?(?:\s+\d+호)?"
        ),
    ),
    _Rule(
        MaskKind.ADDRESS,
        re.compile(
            r"[가-힣]{2,}(?:시|군|구)\s+(?:[가-힣]{2,}구\s+)?"
            r"[가-힣0-9]+(?:동|읍|면|리)\s+\d+(?:-\d+)?(?:번지)?(?:\s+\d+호)?"
        ),
    ),
)


@dataclass(frozen=True)
class Segment:
    """
    검사한 글의 한 토막.

    @param text: 그대로 둔 글. 가린 토막이면 꼬리표("[전화번호 가림]")
    @param mask: 가린 것의 종류. 그대로 둔 토막이면 None
    """

    text: str
    mask: MaskKind | None = None


@dataclass(frozen=True)
class ScanResult:
    """
    글 하나를 검사한 결과. 원래의 글 가운데 가린 부분은 담지 않습니다.

    @param segments: 차례대로 이으면 가린 글이 되는 토막들
    """

    segments: tuple[Segment, ...]

    @property
    def text(self) -> str:
        """가린 글."""
        return "".join(segment.text for segment in self.segments)

    @property
    def counts(self) -> dict[MaskKind, int]:
        """종류마다 가린 곳의 수. 없는 종류는 0입니다."""
        counts = dict.fromkeys(MaskKind, 0)
        for segment in self.segments:
            if segment.mask is not None:
                counts[segment.mask] += 1
        return counts

    @property
    def mask_count(self) -> int:
        """가린 곳의 수."""
        return sum(1 for segment in self.segments if segment.mask is not None)


def normalize_phrases(value: object) -> list[str]:
    """
    저장해 둔 가릴 문구를 읽습니다. 모양이 다르거나 한도를 벗어난 것은 버립니다.

    @param value: 설정에서 읽은 값
    @returns: 앞뒤 빈칸을 뗀 문구들. 같은 문구는 한 번만 담습니다.
    """
    if not isinstance(value, list):
        return []
    phrases: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        phrase = item.strip()
        is_valid_length = MIN_PHRASE_CHARACTERS <= len(phrase) <= MAX_PHRASE_CHARACTERS
        if is_valid_length and phrase not in phrases:
            phrases.append(phrase)
    return phrases[:MAX_PHRASES]


class PrivacyScanner:
    """
    글에서 가릴 곳을 찾는 검사기.

    @param phrases: 사용자가 등록한 가릴 문구. 대소문자를 가리지 않고 찾습니다.
    """

    def __init__(self, phrases: Sequence[str] = ()) -> None:
        # 긴 문구가 먼저 자리를 차지하게 합니다.
        ordered = sorted(normalize_phrases(list(phrases)), key=len, reverse=True)
        self._phrase_patterns = [re.compile(re.escape(phrase), re.IGNORECASE) for phrase in ordered]

    def scan(self, text: str) -> ScanResult:
        """
        글 하나를 검사해 가릴 곳을 꼬리표로 바꿉니다.

        @param text: 살펴볼 글
        @returns: 가린 글의 토막들
        """
        spans = self._find_spans(text)
        if not spans:
            return ScanResult(segments=(Segment(text=text),) if text else ())

        # 자리의 순서대로 그대로 둘 글과 꼬리표를 번갈아 놓습니다.
        segments: list[Segment] = []
        cursor = 0
        for start, end, kind in sorted(spans):
            if start > cursor:
                segments.append(Segment(text=text[cursor:start]))
            segments.append(Segment(text=MASK_LABELS[kind], mask=kind))
            cursor = end
        if cursor < len(text):
            segments.append(Segment(text=text[cursor:]))
        return ScanResult(segments=tuple(segments))

    def _find_spans(self, text: str) -> list[tuple[int, int, MaskKind]]:
        """가릴 자리를 모읍니다. 먼저 찾은 것과 겹치는 자리는 버립니다."""
        taken: list[tuple[int, int, MaskKind]] = []

        def take(start: int, end: int, kind: MaskKind) -> None:
            if start >= end:
                return
            overlaps = any(
                start < other_end and other_start < end for other_start, other_end, _ in taken
            )
            if not overlaps:
                taken.append((start, end, kind))

        # 1) 사용자가 등록한 문구
        for pattern in self._phrase_patterns:
            for match in pattern.finditer(text):
                take(match.start(), match.end(), MaskKind.PHRASE)
        # 2) 이 프로그램이 쓰는 토큰과 비밀번호의 실제 값
        for start, end in find_registered_secrets(text):
            take(start, end, MaskKind.SECRET)
        # 3) 꼴로 찾는 것
        for rule in _RULES:
            for match in rule.pattern.finditer(text):
                take(match.start(rule.group), match.end(rule.group), rule.kind)
        return taken
