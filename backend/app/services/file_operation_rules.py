"""
@file file_operation_rules.py
@description service 계층(SVC-BLT-03) — 파일 동작의 등급 규칙입니다. 어느 경로에 무엇을 하는지에 따라 등급을 올립니다(PC-02).
@module backend.app.services.file_operation_rules

기본은 가벼운 변경(1등급)이고 지우기는 휴지통으로 옮기는 되돌릴 수 있는 변경(2등급)입니다.
영구히 지우는 것은 되돌릴 수 없는 변경(3등급), 시스템 폴더를 바꾸는 것은 금지(4등급)입니다.
프로그램이나 스크립트를 여는 것과 PC를 켤 때 자동으로 실행되는 자리에 두는 것은 승인을 받습니다(2등급).
경로의 글만 보고 판단하며, 호스트 에이전트가 실제 위치로 푼 뒤 시스템 폴더를 한 번 더 막습니다.
"""

from backend.app.tools.base import GradeRaise
from shared.domain.protected_paths import is_protected_path
from shared.domain.tools import PermissionGrade

REASON_PROTECTED = "시스템 폴더나 사용자 폴더 자체는 프라이데이가 바꾸지 않습니다."
REASON_PERMANENT = "휴지통을 거치지 않고 영구히 지웁니다. 되돌릴 수 없습니다."
REASON_RUNS_PROGRAM = "프로그램이나 스크립트를 실행하는 파일입니다."
REASON_STARTUP = "PC를 켜거나 로그인할 때 자동으로 실행되는 자리입니다."

# 열면 무언가가 실행되는 파일의 확장자(소문자).
_RUNNABLE_SUFFIXES = (
    ".exe",
    ".com",
    ".scr",
    ".pif",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".wsh",
    ".hta",
    ".msi",
    ".msp",
    ".msix",
    ".appx",
    ".reg",
    ".cpl",
    ".lnk",
    ".url",
    ".jar",
    ".py",
    ".pyw",
    ".sh",
    ".command",
    ".app",
    ".desktop",
)
# 로그인할 때 자동으로 실행되는 자리(소문자, 구분자는 `/`로 맞춘 뒤 견줍니다).
_STARTUP_MARKS = (
    "/start menu/programs/startup",
    "/.config/autostart",
    "/library/launchagents",
    "/library/launchdaemons",
)


def _raise(grade: PermissionGrade, reason: str) -> GradeRaise:
    return GradeRaise(grade=grade, reason=reason)


def _folded(path: str) -> str:
    """경로를 견주기 좋게 고칩니다(소문자, 구분자 하나로, 끝의 구분자와 빈칸 없이)."""
    return path.strip().replace("\\", "/").rstrip("/ ").casefold()


def is_runnable(path: str) -> bool:
    """
    열면 프로그램이나 스크립트가 실행되는 파일인지 봅니다.

    @param path: 파일의 경로
    @returns: 실행되는 종류의 확장자이면 True
    """
    return _folded(path).endswith(_RUNNABLE_SUFFIXES)


def is_startup_place(path: str) -> bool:
    """
    PC를 켜거나 로그인할 때 자동으로 실행되는 자리인지 봅니다.

    @param path: 파일이나 폴더의 경로
    @returns: 시작 프로그램 폴더이거나 그 안이면 True
    """
    folded = _folded(path) + "/"
    return any(mark + "/" in folded for mark in _STARTUP_MARKS)


def grade_for_open(path: str) -> GradeRaise | None:
    """
    여는 동작의 등급을 정합니다.

    @param path: 열 것의 경로
    @returns: 올릴 등급과 까닭, 올리지 않으면 None
    """
    if is_runnable(path):
        return _raise(PermissionGrade.REVERSIBLE, REASON_RUNS_PROGRAM)
    return None


def grade_for_change(*paths: str) -> GradeRaise | None:
    """
    만들고, 옮기고, 복사해 넣는 동작의 등급을 정합니다.

    @param paths: 바뀌는 경로(옮기기는 원래 자리와 새 자리 모두, 복사는 새 자리만)
    @returns: 올릴 등급과 까닭, 올리지 않으면 None
    """
    if any(is_protected_path(path) for path in paths):
        return _raise(PermissionGrade.FORBIDDEN, REASON_PROTECTED)
    if any(is_startup_place(path) for path in paths):
        return _raise(PermissionGrade.REVERSIBLE, REASON_STARTUP)
    return None


def grade_for_delete(path: str, *, permanent: bool) -> GradeRaise | None:
    """
    지우는 동작의 등급을 정합니다. 기본(휴지통)은 도구의 기본 등급 그대로입니다.

    @param path: 지울 것의 경로
    @param permanent: 휴지통을 거치지 않고 지우는지
    @returns: 올릴 등급과 까닭, 올리지 않으면 None
    """
    if is_protected_path(path):
        return _raise(PermissionGrade.FORBIDDEN, REASON_PROTECTED)
    if permanent:
        return _raise(PermissionGrade.IRREVERSIBLE, REASON_PERMANENT)
    return None
