"""
@file setup.py
@description schema — 첫 설정 화면(UI-18)이 읽는 이 PC의 점검과 모델의 상태, 첫 설정을 마쳤는지의 모양입니다.
@module backend.app.schemas.setup
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from shared.domain.models import ModelStatus


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class CheckState(StrEnum):
    """점검 한 줄의 결과."""

    OK = "ok"  # 맞음
    PROBLEM = "problem"  # 맞지 않음
    UNKNOWN = "unknown"  # 알아볼 수 없음


class OsCheck(_Schema):
    """
    운영체제가 Windows 11인지.

    @param state: 맞는지. 호스트 에이전트가 붙어 있지 않거나 판 번호를 알리지 않으면 알 수 없음
    @param platform: 호스트 에이전트가 알린 운영체제 이름(예: win32). 모르면 None
    @param version: 호스트 에이전트가 알린 판 번호(예: 10.0.22631). 모르면 None
    """

    state: CheckState
    platform: str | None
    version: str | None


class GpuCheck(_Schema):
    """
    GPU 메모리.

    @param total_mb: 작업 실행기가 잰 전체 메모리(MB). 재지 못했거나 잰 값이 낡았으면 None
    @param budget_mb: 일반 모드에서 모델에 쓸 수 있는 예산(MB). 음성 서버의 몫은 뺀 값입니다.
    """

    total_mb: int | None
    budget_mb: int


class DiskCheck(_Schema):
    """
    모델을 두는 저장소의 디스크.

    @param free_bytes: 남은 공간(바이트). 읽지 못했으면 None
    """

    free_bytes: int | None


class PcChecks(_Schema):
    """
    이 PC의 점검.

    @param os: 운영체제
    @param gpu: GPU 메모리
    @param disk: 디스크의 남은 공간
    @param chrome: 웹 검색과 사이트 열기에 쓸 Chrome이 있는지
    """

    os: OsCheck
    gpu: GpuCheck
    disk: DiskCheck
    chrome: CheckState


class ChatModelView(_Schema):
    """
    일반 모드의 대화 자리에 꽂힌 모델.

    @param name: 모델의 이름
    @param quantization: 양자화(예: Q4_K_M). 적지 않았으면 None
    @param size_bytes: 파일의 크기(바이트). 모르면 None
    @param status: 등록부에서의 상태
    """

    name: str
    quantization: str | None
    size_bytes: int | None
    status: ModelStatus


class SpeechModelState(StrEnum):
    """음성 서버가 모델을 올린 상태."""

    READY = "ready"  # 준비됨
    LOADING = "loading"  # 올리는 중(처음에는 내려받기도 함)
    FAILED = "failed"  # 올리지 못함
    STOPPED = "stopped"  # 서버가 떠 있지 않음
    NOT_CONFIGURED = "not_configured"  # 설정을 적지 않아 띄우지 않음


class SpeechModelView(_Schema):
    """
    음성 인식이나 음성 합성의 모델.

    @param name: 설정에 적힌 모델의 이름
    @param state: 서버가 모델을 올린 상태
    """

    name: str
    state: SpeechModelState


class SetupModels(_Schema):
    """
    첫 설정이 보이는 모델들.

    @param chat: 대화 자리의 모델. 비어 있으면 None
    @param stt: 음성 인식 모델
    @param tts: 음성 합성 모델
    @param used_mb: 일반 모드의 자리들이 쓰는 GPU 메모리(MB)
    @param budget_mb: 일반 모드의 예산(MB)
    """

    chat: ChatModelView | None
    stt: SpeechModelView
    tts: SpeechModelView
    used_mb: int
    budget_mb: int


class SetupStatusResponse(_Schema):
    """
    첫 설정의 상태.

    @param completed_at: 첫 설정을 마친 시각. 아직 마치지 않았으면 None
    @param pc: 이 PC의 점검
    @param models: 모델들
    """

    completed_at: datetime | None
    pc: PcChecks
    models: SetupModels


class SetupCompletionResponse(_Schema):
    """
    첫 설정을 마쳤는지. 화면을 처음 그릴 때 첫 설정 화면을 열지 고르는 데 씁니다.

    @param completed_at: 첫 설정을 마친 시각. 아직 마치지 않았으면 None
    """

    completed_at: datetime | None
