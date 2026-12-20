"""
@file screen_service.py
@description service 계층(SVC-BLT-08) — 호스트 에이전트에 화면을 찍게 하고, 그림을 Data Storage에 두고, 시각 모델에 보여 답을 받습니다(VI-01).
@module backend.app.services.screen_service

내장 도구는 호스트 에이전트, 저장소, 추론 엔진에 직접 닿지 않고 이 서비스를 거칩니다.
화면을 보는 일은 주 대화 자리의 모델이 맡습니다(시각 자리는 그 자리와 모델을 함께 씁니다).
"""

import base64
import logging
from dataclasses import dataclass

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.services.slot_runtime_service import (
    SlotEmptyError,
    SlotRuntime,
    SlotRuntimeService,
)
from harness.engines.errors import EngineError, EngineResponseError
from harness.loop.screen_operator import ScreenOperator
from harness.loop.screen_reader import ScreenReader
from shared.config.settings import ScreenSettings
from shared.ports.data_storage import DataStorage
from shared.protocol.host_screen import (
    COMMAND_SCREEN_CAPTURE,
    CaptureTarget,
    ScreenCaptureArguments,
    ScreenCaptureData,
)
from shared.storage.keys import screen_capture_key

logger = logging.getLogger(__name__)

# 화면을 보는 모델이 꽂힌 자리.
SCREEN_MODEL_SLOT = "chat_main"

_DATA_URL_PREFIX = "data:image/png;base64,"
_NO_MODEL = "화면을 볼 모델이 꽂혀 있지 않습니다. 모델 창에서 주 대화 자리에 모델을 꽂아야 합니다."
_MODEL_UNKNOWN = "모델의 배정을 읽지 못해 화면을 볼 수 없습니다."
_MODEL_CANNOT_SEE = (
    "지금 꽂힌 모델({model})은 그림을 받지 못해 화면을 볼 수 없습니다. "
    "그림을 받는 모델을 주 대화 자리에 꽂아야 합니다."
)
_CAPTURE_FAILED = "화면을 찍지 못했습니다. {detail}"
_MODEL_FAILED = "화면을 찍었지만 모델이 읽어 주지 못했습니다."
_EMPTY_ANSWER = "화면을 찍었지만 모델이 아무것도 답하지 않았습니다."
# 추론 서버가 요청을 받고도 오류로 답했을 때 덧붙이는 말. 그림을 읽는 프로젝터(mmproj) 없이 뜬 서버가
# 그림이 든 요청을 물리치는 것이 가장 흔한 까닭이라, 어디를 보면 되는지 알립니다.
_PROJECTOR_HINT = (
    " 추론 서버가 그림이 든 요청을 받지 못했습니다. 모델 창의 '화면 읽기' 자리에 이 모델의 "
    "프로젝터(mmproj) 파일이 꽂혀 있는지 확인해야 합니다."
)


def explain_model_failure(detail: str, error: EngineError) -> str:
    """
    모델이 화면을 읽지 못했다는 말에, 까닭을 짐작할 수 있으면 확인할 곳을 덧붙입니다.

    @param detail: 사용자와 모델에게 전할 말
    @param error: 추론 엔진의 오류
    @returns: 추론 서버가 오류로 답했으면 프로젝터를 확인하라는 말을 붙인 글, 아니면 받은 글 그대로
    """
    if isinstance(error, EngineResponseError):
        return detail + _PROJECTOR_HINT
    return detail


class ScreenError(Exception):
    """화면을 찍거나 읽지 못했을 때의 오류. 글은 모델과 사용자에게 그대로 전합니다."""

    def __init__(self, detail: str) -> None:
        """
        @param detail: 사람이 읽는 까닭
        """
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class ScreenShot:
    """
    찍은 화면 한 장.

    @param storage_key: 그림의 저장 키
    @param image_url: 엔진에 넘길 그림의 데이터 주소
    @param data: 호스트 에이전트가 돌려준 그림과 화면 요소
    """

    storage_key: str
    image_url: str
    data: ScreenCaptureData


@dataclass(frozen=True)
class ScreenAnswer:
    """
    화면을 보고 받은 답.

    @param text: 모델이 화면에서 읽은 내용
    @param app_name: 찍은 창을 가진 프로그램의 이름. 창이 없으면 None
    @param window_title: 찍은 창의 제목. 창이 없으면 None
    """

    text: str
    app_name: str | None
    window_title: str | None


class ScreenService:
    """화면을 찍고 읽는 서비스."""

    def __init__(
        self,
        *,
        host: HostControlService,
        storage: DataStorage,
        slots: SlotRuntimeService,
        settings: ScreenSettings,
    ) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param storage: Data Storage 어댑터
        @param slots: 자리별 실행 구성을 내주는 서비스
        @param settings: 화면 보기와 화면 조작의 한도
        """
        self._host = host
        self._storage = storage
        self._slots = slots
        self._settings = settings
        self._shots = 0

    # ── 찍기 ──────────────────────────────────────────────────

    async def shoot(
        self,
        *,
        long_side: int,
        with_elements: bool = False,
        target: CaptureTarget = CaptureTarget.ACTIVE_WINDOW,
    ) -> ScreenShot:
        """
        호스트 에이전트에 화면을 찍게 하고 그림을 Data Storage에 둡니다.

        @param long_side: 그림의 긴 변(화소). 0이면 설정의 기본값을 씁니다.
        @param with_elements: 화면 요소의 목록도 읽을지
        @param target: 무엇을 찍을지
        @raises ScreenError: 호스트 에이전트가 없거나 찍지 못했을 때
        """
        # 1) 호스트 에이전트에 찍게 합니다. 프라이데이의 창은 늘 빼고 찍습니다.
        arguments = ScreenCaptureArguments(
            target=target,
            max_long_side=long_side or self._settings.default_long_side,
            with_elements=with_elements,
            max_elements=self._settings.max_elements,
        )
        try:
            data = await self._host.run(
                COMMAND_SCREEN_CAPTURE,
                arguments,
                ScreenCaptureData,
                timeout_seconds=self._settings.capture_timeout_seconds,
            )
        except HostControlError as error:
            raise ScreenError(_CAPTURE_FAILED.format(detail=error.detail)) from error

        # 2) 그림을 Data Storage에 둡니다. 정해 둔 장수만 돌려 가며 씁니다.
        storage_key = await self._keep(data.image)
        image_url = _DATA_URL_PREFIX + base64.b64encode(data.image).decode("ascii")
        return ScreenShot(storage_key=storage_key, image_url=image_url, data=data)

    async def _keep(self, image: bytes) -> str:
        """그림을 저장하고 저장 키를 돌려줍니다. 저장하지 못해도 화면을 보는 일은 이어 갑니다."""
        keep = self._settings.capture_keep
        key = screen_capture_key(self._shots % keep if keep > 0 else 0)
        self._shots += 1
        if keep == 0:
            return str(key)
        try:
            await self._storage.write_bytes(key, image)
        except OSError:
            logger.warning("찍은 화면을 Data Storage에 두지 못했습니다: %s", key)
        return str(key)

    # ── 읽기 ──────────────────────────────────────────────────

    async def _runtime(self) -> SlotRuntime:
        """
        화면을 보는 자리의 실행 구성을 내줍니다.

        @raises ScreenError: 모델이 꽂혀 있지 않거나 배정을 읽지 못했을 때
        """
        try:
            return await self._slots.get(SCREEN_MODEL_SLOT)
        except SlotEmptyError as error:
            raise ScreenError(_NO_MODEL) from error
        except Exception as error:
            logger.warning("화면을 볼 모델의 배정을 읽지 못했습니다", exc_info=True)
            raise ScreenError(_MODEL_UNKNOWN) from error

    async def reader(self) -> ScreenReader:
        """
        화면을 읽어 줄 호출을 내줍니다.

        @raises ScreenError: 모델이 꽂혀 있지 않거나 그림을 받지 못하는 모델일 때
        """
        runtime = await self._runtime()
        if not runtime.screen_reader.can_see:
            raise ScreenError(_MODEL_CANNOT_SEE.format(model=runtime.model_name))
        return runtime.screen_reader

    async def operator(self) -> ScreenOperator:
        """
        화면 조작의 한 걸음을 정할 호출을 내줍니다.

        @raises ScreenError: 모델이 꽂혀 있지 않거나 그림을 받지 못하는 모델일 때
        """
        runtime = await self._runtime()
        if not runtime.screen_operator.can_see:
            raise ScreenError(_MODEL_CANNOT_SEE.format(model=runtime.model_name))
        return runtime.screen_operator

    async def look(self, question: str | None) -> ScreenAnswer:
        """
        지금 쓰는 창을 찍어 모델에 보이고, 보이는 것을 글로 받습니다.

        @param question: 사용자가 화면에 대해 물은 말. 없으면 화면을 설명하게 합니다.
        @raises ScreenError: 찍지 못했거나 모델이 읽어 주지 못했을 때
        """
        # 1) 볼 수 있는 모델인지 먼저 봅니다(볼 수 없으면 화면을 찍지 않습니다).
        reader = await self.reader()

        # 2) 찍습니다.
        shot = await self.shoot(long_side=reader.long_side)

        # 3) 모델에 보입니다.
        try:
            text = await reader.read(
                storage_key=shot.storage_key,
                image_url=shot.image_url,
                question=question,
                window=shot.data.window_title,
            )
        except EngineError as error:
            logger.warning("화면을 읽는 모델이 답하지 못했습니다: %s", type(error).__name__)
            raise ScreenError(explain_model_failure(_MODEL_FAILED, error)) from error
        if not text:
            raise ScreenError(_EMPTY_ANSWER)
        return ScreenAnswer(
            text=text, app_name=shot.data.app_name, window_title=shot.data.window_title
        )
