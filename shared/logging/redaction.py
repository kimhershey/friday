"""
@file redaction.py
@description 로깅(CMN-LOG-02) — 로그에 비밀 값이 남지 않도록 가립니다(규칙 8, NF-09).
@module shared.logging.redaction
"""

import re
import threading

REDACTED = "***"

# 값 그대로 등록된 비밀을 가릴 때 쓰는 최소 길이. 너무 짧은 값은 평범한 글자와 겹칩니다.
_MIN_LITERAL_LENGTH = 6

# "이름=값" 꼴에서 값을 가릴 이름들.
_SECRET_NAMES = r"password|passwd|pwd|secret|token|api[_-]?key|authorization"  # noqa: S105

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: Bearer <값>
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), rf"\1{REDACTED}"),
    # scheme://user:password@host
    (re.compile(r"(?i)([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@\s/]+(@)"), rf"\1{REDACTED}\2"),
    # password=값, "token": "값"
    (
        re.compile(
            rf"(?i)(\b[\w-]*(?:{_SECRET_NAMES})[\w-]*\b[\"']?\s*[:=]\s*[\"']?)(?!bearer\b)[^\s\"',;&}}]+"
        ),
        rf"\1{REDACTED}",
    ),
)


class SecretRedactor:
    """
    등록된 비밀 값과 비밀 값처럼 보이는 꼴을 가리는 도구.

    실행 단위는 시작할 때 자신이 읽은 토큰과 비밀번호를 등록합니다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._literals: set[str] = set()

    def register(self, secret: str) -> None:
        """
        값 그대로 가릴 비밀을 등록합니다.

        @param secret: 토큰이나 비밀번호의 실제 값. 너무 짧으면 등록하지 않습니다.
        """
        if len(secret) < _MIN_LITERAL_LENGTH:
            return
        with self._lock:
            self._literals.add(secret)

    def find_registered(self, text: str) -> list[tuple[int, int]]:
        """
        글에서 값 그대로 등록된 비밀이 있는 자리를 찾습니다. 학습 데이터를 내보내기 전의 검사가 씁니다.

        @param text: 살펴볼 글
        @returns: (시작, 끝) 자리의 목록. 끝은 포함하지 않습니다.
        """
        with self._lock:
            literals = sorted(self._literals, key=len, reverse=True)

        spans: list[tuple[int, int]] = []
        for literal in literals:
            start = text.find(literal)
            while start != -1:
                spans.append((start, start + len(literal)))
                start = text.find(literal, start + len(literal))
        return spans

    def redact(self, text: str) -> str:
        """
        글에서 비밀 값을 가립니다.

        @param text: 로그로 나갈 글
        @returns: 비밀 값이 ***로 바뀐 글
        """
        with self._lock:
            literals = sorted(self._literals, key=len, reverse=True)

        # 1) 등록된 값을 먼저 가립니다.
        redacted = text
        for literal in literals:
            redacted = redacted.replace(literal, REDACTED)

        # 2) 등록되지 않았더라도 비밀 값의 꼴이면 가립니다.
        for pattern, replacement in _PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        return redacted


_default_redactor = SecretRedactor()


def register_secret(secret: str) -> None:
    """
    프로세스 전체에서 가릴 비밀 값을 등록합니다.

    @param secret: 토큰이나 비밀번호의 실제 값
    """
    _default_redactor.register(secret)


def redact_text(text: str) -> str:
    """
    기본 가리개로 글의 비밀 값을 가립니다.

    @param text: 로그로 나갈 글
    @returns: 비밀 값이 가려진 글
    """
    return _default_redactor.redact(text)


def find_registered_secrets(text: str) -> list[tuple[int, int]]:
    """
    기본 가리개에 등록된 비밀 값이 글의 어디에 있는지 찾습니다.

    @param text: 살펴볼 글
    @returns: (시작, 끝) 자리의 목록. 끝은 포함하지 않습니다.
    """
    return _default_redactor.find_registered(text)
