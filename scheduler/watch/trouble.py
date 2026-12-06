"""
@file trouble.py
@description 프로세스 감시(SCH-WATCH) — 구성 요소가 거듭 멈추면 사용자에게 알립니다(PW-07).
@module scheduler.watch.trouble

거듭 멈춘 것이 백엔드나 호스트 에이전트면 화면과 음성으로는 알릴 길이 없습니다. 그래서 작업 실행기가
운영체제의 알림 창을 직접 띄웁니다. 알림 창을 쓸 수 없는 곳에서는 로그에만 남깁니다.
"""

import logging
import time
from collections.abc import Callable

from scheduler.watch.ports import FailureNotifier, TroubleDialog, UnitFailureNotifier
from scheduler.watch.registry import ExecutionUnitSpec
from shared.domain.component_trouble import TroubledComponent, trouble_message, trouble_title

logger = logging.getLogger(__name__)

# 실행 단위의 이름과 구성 요소. 추론 서버는 자리마다 이름이 달라 앞머리로 가립니다.
_BY_NAME = {
    "backend": TroubledComponent.BACKEND,
    "web": TroubledComponent.WEB,
    "agent": TroubledComponent.HOST_AGENT,
    "stt": TroubledComponent.SPEECH_RECOGNITION,
    "tts": TroubledComponent.SPEECH_SYNTHESIS,
}
_CHAT_MODEL_PREFIX = "llama-"


def component_of(unit_name: str) -> TroubledComponent:
    """
    실행 단위의 이름으로 사용자에게 알릴 구성 요소를 고릅니다.

    @param unit_name: 실행 단위의 이름(예: backend, llama-chat_main)
    @returns: 구성 요소. 모르는 이름이면 OTHER
    """
    if unit_name.startswith(_CHAT_MODEL_PREFIX):
        return TroubledComponent.CHAT_MODEL
    return _BY_NAME.get(unit_name, TroubledComponent.OTHER)


class UserFailureNotifier(FailureNotifier, UnitFailureNotifier):
    """
    반복 실패를 로그에 남기고 알림 창으로 사용자에게 알리는 구현.

    @param dialog: 알림 창을 띄우는 쪽. 쓸 수 없으면 None이고, 그때는 로그에만 남깁니다.
    @param locale: 알리는 글의 표시 언어(ko, en)
    @param retry_seconds: 반복 실패 뒤 다시 띄우기까지 쉬는 시간. 글에 적습니다.
    @param repeat_seconds: 같은 실행 단위의 알림 창을 다시 띄우기까지 두는 간격. 계속 멈추는 동안
        창이 몇 분마다 뜨지 않게 합니다.
    @param clock: 단조 증가 시계. 테스트에서 바꿔 끼웁니다.
    """

    def __init__(
        self,
        *,
        dialog: TroubleDialog | None,
        locale: str,
        retry_seconds: float,
        repeat_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._dialog = dialog
        self._locale = locale
        self._retry_seconds = retry_seconds
        self._repeat_seconds = repeat_seconds
        self._clock = clock
        # 실행 단위마다 마지막으로 알림 창을 띄운 때.
        self._shown_at: dict[str, float] = {}

    async def notify_repeated_failure(self, spec: ExecutionUnitSpec, failure_count: int) -> None:
        """감시기가 지켜보는 실행 단위(백엔드, 웹 서버, 호스트 에이전트)가 거듭 멈췄을 때 알립니다."""
        await self.notify_unit(spec.name, failure_count)

    async def notify_unit(self, unit_name: str, failure_count: int) -> None:
        """
        이름으로 가리키는 실행 단위가 거듭 멈췄음을 알립니다. 추론 서버와 음성 서버의 관리자가 씁니다.

        @param unit_name: 실행 단위의 이름
        @param failure_count: 정해 둔 시간 안에 멈춘 횟수
        """
        # 1) 로그에는 늘 남깁니다.
        logger.error(
            "%s가 반복해서 실패했습니다(%d회). %.0f초 뒤 다시 띄웁니다.",
            unit_name,
            failure_count,
            self._retry_seconds,
        )
        if self._dialog is None:
            return

        # 2) 같은 실행 단위를 방금 알렸으면 창은 다시 띄우지 않습니다.
        now = self._clock()
        shown_at = self._shown_at.get(unit_name)
        if shown_at is not None and now - shown_at < self._repeat_seconds:
            return
        self._shown_at[unit_name] = now

        # 3) 알림 창을 띄웁니다. 창을 띄우지 못해도 감시는 이어 갑니다.
        message = trouble_message(
            self._locale,
            component_of(unit_name),
            failure_count=failure_count,
            retry_seconds=self._retry_seconds,
        )
        try:
            self._dialog.show(trouble_title(self._locale), message)
        except OSError:
            logger.warning("알림 창을 띄우지 못했습니다: %s", unit_name)
