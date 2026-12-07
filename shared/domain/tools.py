"""
@file tools.py
@description 공용 낱말 — 도구의 권한 등급, 실행 위치, 승인과 실행 결과의 구분입니다. DB, 백엔드, 화면이 같은 값을 씁니다.
@module shared.domain.tools

등급은 다섯 단계입니다. 0·1등급은 바로 수행하고, 2·3등급은 사용자의 승인을 받은 뒤 수행하며,
4등급은 설정으로도 풀 수 없는 금지입니다. 등급은 인자에 따라 올라가기만 합니다.
"""

from enum import IntEnum, StrEnum


class PermissionGrade(IntEnum):
    """도구 실행의 권한 등급."""

    # 조회. 아무것도 바꾸지 않습니다.
    READ = 0
    # 쉽게 되돌릴 수 있는 가벼운 변경.
    LIGHT = 1
    # 되돌릴 수 있는 변경. 승인을 받습니다.
    REVERSIBLE = 2
    # 되돌릴 수 없는 변경. 되돌릴 수 없음을 알리고 승인을 받습니다.
    IRREVERSIBLE = 3
    # 금지. 언제나 거부합니다.
    FORBIDDEN = 4


# 사용자의 승인을 받아야 수행하는 등급.
APPROVAL_GRADES: frozenset[PermissionGrade] = frozenset(
    {PermissionGrade.REVERSIBLE, PermissionGrade.IRREVERSIBLE}
)


def needs_approval(grade: PermissionGrade) -> bool:
    """
    이 등급의 동작이 승인을 받아야 하는지 봅니다.

    @param grade: 판정한 등급
    @returns: 2등급이나 3등급이면 True
    """
    return grade in APPROVAL_GRADES


class ExecutionLocation(StrEnum):
    """도구가 실제로 도는 곳."""

    BACKEND = "backend"
    HOST_AGENT = "host_agent"
    CHROME = "chrome"
    JOB_RUNNER = "job_runner"
    MCP = "mcp"


class ToolGroup(StrEnum):
    """도구의 묶음. 화면의 도구 창이 이 묶음으로 나눠 보입니다. 묶음에 속한 도구가 생길 때 더합니다."""

    LOOKUP = "lookup"
    MEMORY = "memory"
    WEB = "web"
    BROWSER = "browser"
    APPS = "apps"
    FILES = "files"
    SYSTEM_SETTINGS = "system_settings"
    POWER = "power"
    SHELL = "shell"
    SCHEDULES = "schedules"
    # 이름을 붙여 저장한 절차(AG-07).
    PROCEDURES = "procedures"
    SCREEN = "screen"
    FEEDBACK = "feedback"
    # 프라이데이의 화면과 듣기(화면 열고 닫기, 기능 창, 음소거).
    DISPLAY = "display"
    # 사용자가 붙인 MCP 서버의 도구. 도구 창의 MCP 서버 탭에 따로 보입니다.
    MCP = "mcp"


class ToolCapability(StrEnum):
    """도구가 쓰는 능력. 실행 모드에 따라 막을 때 봅니다."""

    NETWORK = "network"
    FILE_WRITE = "file_write"
    SHELL = "shell"


class RequestChannel(StrEnum):
    """동작을 요청한 길."""

    VOICE = "voice"
    SCREEN = "screen"
    TASK = "task"
    UNATTENDED = "unattended"


class DecisionChannel(StrEnum):
    """승인이나 거부를 받은 길."""

    VOICE = "voice"
    SCREEN = "screen"


class ApprovalStatus(StrEnum):
    """승인 요청의 상태."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    # 기다리는 시간 안에 대답이 없어 취소했습니다.
    TIMED_OUT = "timed_out"
    # 턴이 멈췄거나 백엔드가 내려가 취소했습니다.
    CANCELLED = "cancelled"


class ExecutionOutcome(StrEnum):
    """도구 호출 하나가 어떻게 끝났는지. 활동 기록에 남깁니다."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    # 사용자가 거부했습니다.
    DENIED = "denied"
    # 금지된 동작이거나 이 실행 모드에서 쓸 수 없어 수행하지 않았습니다.
    REFUSED = "refused"
    # 승인을 기다리다 대답이 없어 취소했습니다.
    APPROVAL_TIMED_OUT = "approval_timed_out"
    # 턴이 멈춰 수행하지 않았거나 수행하다 그만뒀습니다.
    CANCELLED = "cancelled"
    # 인자의 형식이 틀려 수행하지 않았습니다.
    INVALID = "invalid"
    # 실행 시간 제한을 넘겼습니다.
    TIMED_OUT = "timed_out"


# 도구 이름과 화면에 보이는 이름의 최대 길이.
MAX_TOOL_NAME_CHARACTERS = 100
MAX_ACTION_TITLE_CHARACTERS = 200
