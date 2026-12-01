"""
@file host_control.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 PC 제어와 조회를 시키는 메시지입니다(IF-03).
@module shared.protocol.host_control

백엔드가 명령 하나를 요청으로 보내면, 호스트 에이전트는 그 요청의 식별 값을 `reply_to`에 적어 결과를 답합니다.
명령마다 인자와 결과의 모양을 여기에 두어 양쪽이 같은 모델로 검증합니다. 새 명령은 이름과 모델을 더합니다.
"""

from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

# 백엔드 → 호스트 에이전트
KIND_CONTROL_REQUEST = "control.request"
KIND_CONTROL_CANCEL = "control.cancel"
# 호스트 에이전트 → 백엔드
KIND_CONTROL_RESULT = "control.result"

# 자기소개에 적는 기능 이름. PC 제어와 조회 명령을 받을 수 있음(HST-CTL-01).
CAPABILITY_CONTROL = "control"

# 명령 이름.
COMMAND_SYSTEM_STATUS = "system.status"

_CommandName = Annotated[str, Field(min_length=1, max_length=64)]
_Bytes = Annotated[int, Field(ge=0)]
_Percent = Annotated[float, Field(ge=0)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ControlErrorCode(StrEnum):
    """명령을 하지 못한 까닭의 종류."""

    # 이 호스트 에이전트(운영체제)가 할 수 없는 명령.
    UNSUPPORTED = "unsupported"
    # 인자의 모양이 명령과 맞지 않음.
    INVALID_ARGUMENTS = "invalid_arguments"
    # 하다가 실패함. 까닭은 detail에 적습니다.
    FAILED = "failed"
    # 시간 제한을 넘김.
    TIMED_OUT = "timed_out"
    # 백엔드가 그만두라고 함.
    CANCELLED = "cancelled"


class ControlRequest(_Message):
    """
    백엔드가 호스트 에이전트에 시키는 명령 하나.

    권한 등급의 판정과 승인은 백엔드의 도구 게이트웨이가 이미 마쳤습니다.

    @param command: 명령 이름(COMMAND_ 값)
    @param arguments: 명령의 인자. 명령마다 정해 둔 모델로 검증합니다.
    @param timeout_seconds: 이 시간 안에 끝내지 못하면 그만두고 timed_out으로 답합니다.
    """

    command: _CommandName
    arguments: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: Annotated[float, Field(gt=0, le=3600)]


class ControlCancel(_Message):
    """
    하고 있는 명령을 그만두라는 요청. 사용자가 멈추라고 했을 때 보냅니다(AG-03).

    @param request_id: 그만둘 요청의 식별 값
    """

    request_id: Annotated[str, Field(min_length=1, max_length=64)]


class ControlResult(_Message):
    """
    명령의 결과. 봉투의 `reply_to`에 요청의 식별 값을 적어 보냅니다.

    @param ok: 해냈는지
    @param data: 결과. 명령마다 정해 둔 모델의 모양입니다.
    @param error_code: 하지 못했을 때 까닭의 종류
    @param error_detail: 하지 못했을 때 사람이 읽는 까닭. 비밀 값은 넣지 않습니다.
    """

    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: ControlErrorCode | None = None
    error_detail: str | None = None


# ── system.status: PC의 상태 조회 (PC-05, HST-CTL-04) ─────────


class SystemStatusArguments(_Message):
    """
    @param process_limit: 많이 쓰는 순서로 알려 줄 프로그램의 수
    """

    process_limit: Annotated[int, Field(ge=1, le=20)] = 5


class ProcessUsage(_Message):
    """
    실행 중인 프로그램 하나가 쓰는 자원.

    같은 이름의 프로세스는 하나로 묶어 더합니다(브라우저처럼 여러 프로세스로 도는 프로그램).

    @param name: 프로그램의 이름
    @param pid: 묶은 것 가운데 메모리를 가장 많이 쓰는 프로세스의 번호
    @param process_count: 같은 이름으로 묶은 프로세스의 수
    @param cpu_percent: CPU 사용률의 합(코어 하나를 다 쓰면 100)
    @param memory_bytes: 쓰는 메모리의 합
    """

    name: str
    pid: int
    process_count: Annotated[int, Field(ge=1)] = 1
    cpu_percent: _Percent
    memory_bytes: _Bytes


class DiskUsage(_Message):
    """
    디스크 하나의 사용량.

    @param mount: 드라이브나 마운트 위치(예: C:\\)
    @param total_bytes: 전체 크기
    @param used_bytes: 쓴 크기
    """

    mount: str
    total_bytes: _Bytes
    used_bytes: _Bytes


class SystemStatusData(_Message):
    """
    PC의 지금 상태.

    @param cpu_percent: 전체 CPU 사용률(0~100)
    @param cpu_count: 논리 코어의 수
    @param memory_total_bytes: 전체 메모리
    @param memory_used_bytes: 쓰고 있는 메모리
    @param disks: 디스크별 사용량
    @param network_sent_bytes_per_second: 잰 동안의 보내는 속도
    @param network_received_bytes_per_second: 잰 동안의 받는 속도
    @param process_count: 실행 중인 프로세스의 수
    @param top_by_memory: 메모리를 많이 쓰는 프로그램(많은 순서)
    @param top_by_cpu: CPU를 많이 쓰는 프로그램(많은 순서)
    """

    cpu_percent: _Percent
    cpu_count: Annotated[int, Field(ge=1)]
    memory_total_bytes: _Bytes
    memory_used_bytes: _Bytes
    disks: list[DiskUsage] = Field(default_factory=list)
    network_sent_bytes_per_second: _Percent = 0
    network_received_bytes_per_second: _Percent = 0
    process_count: Annotated[int, Field(ge=0)] = 0
    top_by_memory: list[ProcessUsage] = Field(default_factory=list)
    top_by_cpu: list[ProcessUsage] = Field(default_factory=list)
