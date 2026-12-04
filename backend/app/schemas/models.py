"""
@file models.py
@description 모델 관리(SVC-MODEL) — 모델 등록부, 가져오기, 자리 배정 API의 요청과 응답 모양입니다.
@module backend.app.schemas.models

화면의 모델 창(FW-01)이 쓰는 값입니다. 자리와 상태의 이름은 부호로만 보내고, 화면에 보일
문구는 웹이 고릅니다(UI-08). 파일의 위치는 저장 키로도 내보내지 않습니다(규칙 6).
"""

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode

_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
_Version = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
_Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
_ProfileId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

MAX_URL_CHARACTERS = 2000


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# ── 모델 등록부 ──────────────────────────────────────────


class LicenseView(_Schema):
    """
    모델의 라이선스 기록.

    @param name: 라이선스 이름
    @param commercial_use: 상업 이용이 되는지. 모르면 None
    @param shareable: 지인에게 줄 수 있는지. 모르면 None
    """

    name: str | None
    commercial_use: bool | None
    shareable: bool | None


class ImportProgressView(_Schema):
    """
    가져오기 작업의 진행. 화면의 "검증 중 5 / 7"을 만듭니다.

    @param job_id: 작업 번호
    @param step: 지금 단계의 부호. 아직 기다리는 중이면 None
    @param step_number: 지금 단계의 순번(1부터). 기다리는 중이면 0
    @param step_count: 전체 단계 수
    @param progress: 전체 진행 정도(0~1)
    @param cancel_requested: 취소를 요청해 둔 상태인지
    """

    job_id: uuid.UUID
    step: str | None
    step_number: int
    step_count: int
    progress: float | None
    cancel_requested: bool


class SlotUse(_Schema):
    """모델이 꽂혀 있는 자리 하나."""

    operating_mode: OperatingMode
    slot: str


class ModelView(_Schema):
    """
    등록부의 모델 하나.

    @param memory_mb: 이 모델을 올릴 때 쓰는 GPU 메모리. 크기를 아직 모르면 None
    @param memory_is_estimated: 메모리가 실측값이 아니라 파일 크기로 어림한 값인지
    @param profile_id: 연결된 프로필. 없으면 기본 프로필을 씁니다.
    @param import_progress: 가져오는 중일 때의 진행
    @param in_use: 꽂혀 있는 자리. 꽂혀 있으면 지우거나 보관할 수 없습니다.
    @param base_model: 학습 결과물의 기반 모델(사람이 읽는 이름)
    @param base_model_id: 어댑터일 때, 함께 올리는 바탕 모델의 번호
    """

    id: uuid.UUID
    name: str
    version: str
    kind: ModelKind
    model_format: ModelFormat
    quantization: str | None
    size_bytes: int | None
    memory_mb: int | None
    memory_is_estimated: bool
    status: ModelStatus
    status_detail: str | None
    license: LicenseView
    origin_kind: OriginKind
    origin_ref: str
    base_model: str | None
    base_model_id: uuid.UUID | None
    dataset_version: str | None
    profile_id: str | None
    capabilities: dict[str, object]
    measurements: dict[str, object]
    import_progress: ImportProgressView | None
    in_use: list[SlotUse]
    created_at: datetime
    updated_at: datetime


class ModelList(_Schema):
    """등록부의 모델 목록."""

    items: list[ModelView]


class ProfileList(_Schema):
    """고를 수 있는 프로필의 이름."""

    items: list[str]


class _ImportBase(_Schema):
    """
    가져오기 요청에 공통으로 적는 값.

    @param base_model: 학습 결과물의 기반 모델(사람이 읽는 이름). 비우면 바탕 모델의 이름을 씁니다.
    @param base_model_id: GGUF 어댑터를 얹을 바탕 모델. GGUF 어댑터는 꼭 적어야 합니다.
    """

    name: _Name
    version: _Version = ""
    kind: ModelKind
    model_format: ModelFormat
    quantization: _Short | None = None
    license_name: _Short | None = None
    license_commercial_use: bool | None = None
    license_shareable: bool | None = None
    profile_id: _ProfileId | None = None
    base_model: _Short | None = None
    base_model_id: uuid.UUID | None = None
    dataset_version: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None


class ImportFromUrlBody(_ImportBase):
    """
    주소에서 모델을 가져오는 요청.

    @param url: 모델 파일의 주소. https만 받습니다.
    """

    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_URL_CHARACTERS)]

    @field_validator("url")
    @classmethod
    def _url_is_https(cls, value: str) -> str:
        parts = urlsplit(value)
        has_credentials = parts.username is not None or parts.password is not None
        if parts.scheme != "https" or not parts.hostname or has_credentials:
            raise ValueError("https 주소만 받고, 주소에 계정 정보를 넣을 수 없습니다")
        return value


class UploadRequestBody(_ImportBase):
    """
    이 PC의 파일을 올려 가져오는 요청. 웹 서버가 권한을 확인한 뒤에 보냅니다.

    @param file_name: 올릴 파일의 이름(표시와 기록용)
    @param size_bytes: 올릴 파일의 크기. 올린 양이 이 값과 다르면 받지 않습니다.
    @param external_training: PC 밖에서 학습한 결과물인지
    """

    file_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    size_bytes: Annotated[int, Field(ge=1)]
    external_training: bool = False


class UploadTicketView(_Schema):
    """
    올리기 표. 화면은 이 표로 백엔드에 파일을 한 번 올릴 수 있습니다(IF-10).

    @param model: 가져오는 중으로 등록된 모델
    @param upload_path: 파일을 올릴 백엔드의 경로(PUT)
    @param token: 한 번 쓰고 버리는 표. 기록에 남기지 않습니다.
    @param expires_at: 표가 끝나는 시각
    """

    model: ModelView
    upload_path: str
    token: str
    expires_at: datetime


class UploadResult(_Schema):
    """
    올리기가 끝난 결과.

    @param model_id: 모델 번호
    @param size_bytes: 받은 크기
    @param job_id: 이어서 검증을 맡은 작업의 번호
    """

    model_id: uuid.UUID
    size_bytes: int
    job_id: uuid.UUID


class ProfileLinkBody(_Schema):
    """모델에 연결할 프로필."""

    profile_id: _ProfileId


# ── 자리 배정 ───────────────────────────────────────────


class SlotView(_Schema):
    """
    자리 하나.

    @param kinds: 이 자리에 꽂을 수 있는 모델의 종류
    @param uses_gpu: GPU 메모리 예산에 넣어 셈하는 자리인지
    @param shares_with: 비워 두면 모델을 함께 쓰는 자리
    @param model_id: 이 자리에 직접 꽂은 모델. 비어 있으면 None
    @param effective_model_id: 실제로 쓰는 모델(함께 쓰는 자리의 모델 포함)
    @param shared_from: 모델을 함께 쓰고 있는 자리. 메모리를 더 쓰지 않습니다.
    @param memory_mb: 이 자리가 더 쓰는 GPU 메모리
    @param memory_is_estimated: 메모리가 어림값인지
    """

    name: str
    kinds: list[ModelKind]
    uses_gpu: bool
    shares_with: str | None
    model_id: uuid.UUID | None
    model_name: str | None
    effective_model_id: uuid.UUID | None
    shared_from: str | None
    memory_mb: int
    memory_is_estimated: bool


class SlotBoard(_Schema):
    """
    운영 모드 하나의 자리 배정 묶음과 GPU 메모리 셈.

    @param saved: 저장된 배정인지. 확인만 한 조합이면 False
    @param total_mb: GPU 메모리 전체
    @param budget_mb: 이 모드의 예산
    @param used_mb: 이 조합이 쓰는 메모리
    @param remaining_mb: 예산까지 남은 메모리
    @param over_mb: 예산을 넘은 메모리. 0보다 크면 저장할 수 없습니다.
    """

    operating_mode: OperatingMode
    saved: bool
    total_mb: int
    budget_mb: int
    used_mb: int
    remaining_mb: int
    over_mb: int
    within_budget: bool
    slots: list[SlotView]


class SlotAssignmentsBody(_Schema):
    """
    자리 배정 묶음. 적지 않은 자리는 지금 배정을 그대로 둡니다.

    @param assignments: 자리 이름과 꽂을 모델. 비울 자리는 null
    """

    assignments: dict[str, uuid.UUID | None]


class DeploymentView(_Schema):
    """배치 기록 한 줄."""

    id: uuid.UUID
    operating_mode: OperatingMode
    slot: str
    model_id: uuid.UUID | None
    previous_model_id: uuid.UUID | None
    budget: dict[str, object]
    created_at: datetime


class DeploymentList(_Schema):
    """배치 기록 목록."""

    items: list[DeploymentView]
