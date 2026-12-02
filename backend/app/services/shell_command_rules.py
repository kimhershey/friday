"""
@file shell_command_rules.py
@description service 계층(SVC-BLT-07) — 셸 명령의 등급 규칙입니다. 명령의 글을 보고 등급을 올립니다(PC-04).
@module backend.app.services.shell_command_rules

셸 명령은 기본이 승인을 받는 2등급입니다. 지우거나, PC 밖으로 보내거나, 계정과 시스템 설정을 바꾸거나,
내용이 가려진 명령은 되돌릴 수 없는 변경(3등급)으로 올리고, 금지 목록의 일(디스크 포맷, 보안 프로그램 끄기,
저장된 비밀번호 읽기, 프라이데이 자신의 기록 바꾸기, 시스템 폴더 지우기)은 금지(4등급)로 올려 언제나 거부합니다.

글의 모양으로 가려내는 것이라 빠져나갈 길이 있습니다. 그래서 어떤 명령이든 사용자가 명령의 글을 직접 보고
승인해야 돌고, 이 규칙은 위험한 것을 더 무겁게 묻거나 미리 막는 데만 씁니다.
"""

import re

from backend.app.tools.base import GradeRaise
from shared.domain.protected_paths import is_protected_path
from shared.domain.tools import PermissionGrade

REASON_FORMAT = "디스크를 포맷하거나 통째로 지우는 명령은 프라이데이가 하지 않습니다."
REASON_SECURITY = "보안 프로그램이나 방화벽을 끄는 명령은 프라이데이가 하지 않습니다."
REASON_SECRETS = "저장된 비밀번호를 읽어 내는 명령은 프라이데이가 하지 않습니다."
REASON_SELF = "프라이데이 자신의 권한 등급이나 활동 기록을 바꾸는 명령은 하지 않습니다."
REASON_SYSTEM_FOLDER = "시스템 폴더나 사용자 폴더 자체를 지우거나 옮기는 명령은 하지 않습니다."
REASON_DELETES = "휴지통을 거치지 않고 지우는 명령입니다. 되돌릴 수 없습니다."
REASON_SENDS = "PC 밖으로 내용을 보내는 명령입니다. 보낸 뒤에는 되돌릴 수 없습니다."
REASON_ACCOUNT = "계정이나 시스템의 설정을 바꾸는 명령입니다. 되돌리기 어렵습니다."
REASON_HIDDEN = (
    "내용이 가려져 있거나 내려받아 바로 실행하는 명령이라, 무엇을 하는지 미리 알 수 없습니다."
)

# 한 명령 안에서 다음 명령으로 넘어가기 전까지의 글.
_SAME = r"[^;|&\n]*"


def _pattern(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), re.IGNORECASE)


# ── 금지(4등급) ───────────────────────────────────────────────

_FORMAT = _pattern(
    r"\bformat(\.com)?\s+[a-z]:",
    r"\b(format-volume|clear-disk|initialize-disk|remove-partition)\b",
    r"\b(diskpart|wipefs|fdisk|parted)\b",
    r"\bmkfs(\.\w+)?\b",
    rf"\bdd\b{_SAME}\bof=/dev/",
    r"\bcipher\s+/w",
)
_SECURITY = _pattern(
    rf"\b(set|add)-mppreference\b{_SAME}-(disable|exclusion)",
    r"\b(stop-service|set-service|sc(\.exe)?\s+(stop|config|delete)|net\s+stop)\b"
    rf"{_SAME}\b(windefend|mpssvc|securityhealthservice|wscsvc|sense)\b",
    rf"\bnetsh\b{_SAME}firewall\b{_SAME}\b(off|disable)\b",
    rf"\bset-netfirewallprofile\b{_SAME}-enabled\s+(\$?false|0)\b",
    rf"\b(uninstall-windowsfeature|disable-windowsoptionalfeature)\b{_SAME}defender",
    r"disable(antispyware|realtimemonitoring|behaviormonitoring)",
    r"\benablelua\b",
    r"\bbcdedit\b",
    r"\bsetenforce\s+0\b",
    r"\bufw\s+disable\b",
    r"\bspctl\s+--master-disable\b",
    r"\bcsrutil\s+disable\b",
)
_SECRETS = _pattern(
    rf"\bnetsh\b{_SAME}\bwlan\b{_SAME}key\s*=\s*clear",
    rf"\bcmdkey\b{_SAME}/list",
    r"\b(get-storedcredential|vaultcmd|mimikatz)\b",
    r"\bsecurity\s+find-(generic|internet)-password\b",
    rf"\breg(\.exe)?\s+save\b{_SAME}\\(sam|security)\b",
    r"/etc/shadow\b",
    r"login data\b|\blogins\.json\b|\bkey4\.db\b",
)
# 프라이데이의 DB를 고치는 명령.
_SELF_TARGET = re.compile(r"friday", re.IGNORECASE)
_SELF_CHANGE = _pattern(
    r"\b(psql|pg_restore|dropdb|sqlcmd)\b",
    r"\b(drop\s+(table|database)|truncate|delete\s+from|alter\s+table)\b",
    r"\bupdate\s+\w+\s+set\b",
)

# ── 되돌릴 수 없는 변경(3등급) ─────────────────────────────────

_DELETE_VERBS = (
    r"(?<![\w-])(remove-item|rm|del|erase|rd|rmdir|ri|unlink|shred)(?![\w-])",
    r"\b(clear-content|clear-recyclebin|remove-itemproperty)\b",
)
_MOVE_VERBS = (r"(?<![\w-])(move-item|mv|move|ren|rename|rename-item)(?![\w-])",)
_DELETES = _pattern(
    *_DELETE_VERBS,
    r"\breg(\.exe)?\s+delete\b",
    r"\bgit\s+(clean|reset\s+--hard)\b",
    r"\bdrop\s+(table|database)\b",
)
_REMOVES_OR_MOVES = _pattern(*_DELETE_VERBS, *_MOVE_VERBS)
_SENDS = _pattern(
    r"\bsend-mailmessage\b",
    rf"\b(curl|wget)(\.exe)?\b{_SAME}(\s-[dFT]\b|--data|--form|--upload-file|--post-data|--post-file)",
    rf"\b(curl|wget)(\.exe)?\b{_SAME}(-X\s*|--request\s+|--method[= ])(post|put|patch|delete)\b",
    rf"\b(invoke-webrequest|invoke-restmethod|iwr|irm)\b{_SAME}-method\s+(post|put|patch|delete)\b",
    r"(?<![\w-])(scp|sftp|ftp|rsync|ssh|nc|ncat)(\.exe)?(?![\w-])",
    r"\bgit\s+push\b",
)
_ACCOUNT = _pattern(
    r"\bnet(\.exe)?\s+(user|localgroup|accounts)\b",
    r"\b(new|set|remove|add|disable|enable)-local(user|groupmember)\b",
    r"\b(passwd|chpasswd|useradd|usermod|userdel)\b",
    r"\b(icacls|takeown|set-executionpolicy|new-service)\b",
    r"\bsc(\.exe)?\s+create\b",
    rf"\bschtasks\b{_SAME}/(create|delete|change)\b",
    r"\b(register|unregister)-scheduledtask\b",
    r"\breg(\.exe)?\s+(add|import)\b",
    rf"\b(set|new)-itemproperty\b{_SAME}\b(hklm|hkcu|registry)",
    r"\b(sudo|runas)\b",
    rf"\bstart-process\b{_SAME}-verb\s+runas\b",
)
_HIDDEN = _pattern(
    r"\s-e(nc(odedcommand)?)?\s+[a-z0-9+/=]{16,}",
    r"\b(iex|invoke-expression|eval)\b",
    r"frombase64string|downloadstring|downloadfile",
    r"\bbase64\s+(-d|--decode)\b",
    rf"\bcertutil\b{_SAME}-decode",
    r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n]*\|\s*"
    r"(sh|bash|zsh|python\d?|powershell|pwsh)\b",
)

# 명령 안에서 경로처럼 보이는 낱말: 따옴표 안의 글, 그리고 드라이브·`/`·`~`로 시작하는 낱말.
_QUOTED = re.compile(r"\"([^\"]+)\"|'([^']+)'")
_BARE_PATH = re.compile(r"(?<![\w.\-:/\\])([a-zA-Z]:[\\/][^\s;|&<>\"']*|[/~][^\s;|&<>\"']*)")
_PATH_START = re.compile(r"^([a-zA-Z]:[\\/]|/|~)")
# 쓰는 곳으로 흔히 넘기지만 아무것도 바꾸지 않는 자리.
_HARMLESS_PATHS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
_WILDCARD_TAIL = re.compile(r"[\\/]?\*+$")
# `/s`, `/q` 같은 cmd의 선택 인자(한두 글자)는 경로가 아닙니다.
_CMD_SWITCH = re.compile(r"^/[a-zA-Z]{1,2}$")
# 변수로 적은 지키는 자리: 사용자 폴더 자체(그 안은 아님)와 시스템 폴더(그 안까지).
_PROTECTED_VARIABLES = _pattern(
    r"(\$home|\$\{home\}|\$env:userprofile|%userprofile%)([\\/]\**)?(?=[\s;|&\"')]|$)",
    r"(\$env:|%)(windir|systemroot|systemdrive|programfiles|programfiles\(x86\)|programdata)\b",
)


def _raise(grade: PermissionGrade, reason: str) -> GradeRaise:
    return GradeRaise(grade=grade, reason=reason)


def _paths(command: str) -> list[str]:
    """명령에서 경로처럼 보이는 낱말을 뽑습니다."""
    quoted = [first or second for first, second in _QUOTED.findall(command)]
    candidates = [text for text in quoted if _PATH_START.match(text)]
    candidates += _BARE_PATH.findall(_QUOTED.sub(" ", command))
    paths: list[str] = []
    for candidate in candidates:
        if _CMD_SWITCH.match(candidate) or candidate in _HARMLESS_PATHS:
            continue
        # `C:\*`나 `~/*`처럼 폴더 안을 통째로 가리키면 그 폴더로 봅니다.
        stripped = _WILDCARD_TAIL.sub("", candidate)
        paths.append(stripped or candidate[0])
    return paths


def touches_protected_path(command: str) -> bool:
    """
    지우거나 옮기는 명령이 시스템 폴더나 사용자 폴더 자체를 가리키는지 봅니다.

    @param command: 셸 명령
    @returns: 지우거나 옮기는 말이 있고, 지키는 경로가 들어 있으면 True
    """
    if _REMOVES_OR_MOVES.search(command) is None:
        return False
    if _PROTECTED_VARIABLES.search(command):
        return True
    return any(is_protected_path(path) for path in _paths(command))


def _forbidden_reason(command: str) -> str | None:
    """금지 목록에 드는 명령이면 그 까닭을 내줍니다."""
    if _FORMAT.search(command):
        return REASON_FORMAT
    if _SECURITY.search(command):
        return REASON_SECURITY
    if _SECRETS.search(command):
        return REASON_SECRETS
    if _SELF_TARGET.search(command) and _SELF_CHANGE.search(command):
        return REASON_SELF
    if touches_protected_path(command):
        return REASON_SYSTEM_FOLDER
    return None


def _irreversible_reason(command: str) -> str | None:
    """되돌릴 수 없는 명령이면 그 까닭을 내줍니다."""
    if _HIDDEN.search(command):
        return REASON_HIDDEN
    if _DELETES.search(command):
        return REASON_DELETES
    if _SENDS.search(command):
        return REASON_SENDS
    if _ACCOUNT.search(command):
        return REASON_ACCOUNT
    return None


def grade_for_command(command: str) -> GradeRaise | None:
    """
    셸 명령의 등급을 정합니다. 기본(2등급)은 도구의 기본 등급 그대로입니다.

    @param command: 셸 명령
    @returns: 올릴 등급과 까닭, 올리지 않으면 None
    """
    forbidden = _forbidden_reason(command)
    if forbidden is not None:
        return _raise(PermissionGrade.FORBIDDEN, forbidden)
    irreversible = _irreversible_reason(command)
    if irreversible is not None:
        return _raise(PermissionGrade.IRREVERSIBLE, irreversible)
    return None
