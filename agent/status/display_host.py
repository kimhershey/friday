"""
@file display_host.py
@description 표시 창 관리(HST-STAT-04) — 표시 창 프로세스입니다. 호스트 에이전트가 보낸 주문대로 창을 만들고 옮기고 띄우고 감춥니다.
@module agent.status.display_host

창을 그리는 도구는 프로그램의 주 스레드를 잡고 있어야 해서, 호스트 에이전트와 다른 프로세스로 돕니다.
이 프로세스가 죽어도 마이크, 단축키, 긴급 정지는 그대로 듣습니다(NF-11).
- 주문은 표준 입력으로 한 줄에 하나씩 옵니다. 주문에는 화면 토큰이 실려 있어 로그에 남기지 않습니다.
- 표준 입력이 닫히면(호스트 에이전트가 끝나면) 창을 모두 닫고 끝납니다.
"""

import logging
import sys
from collections.abc import Callable, Iterable

from pydantic import ValidationError

from agent.status.display_messages import DisplayOrders, WindowOrder
from agent.status.web_ready import is_web_ready
from agent.status.webview2_windows import build_window_host
from agent.status.window_backend import WindowBackend
from shared.config.settings import (
    AgentDisplaySettings,
    AgentScreenSettings,
    LoggingSettings,
    ScreenAccessSettings,
)
from shared.logging.redaction import register_secret
from shared.logging.setup import configure_logging

logger = logging.getLogger(__name__)

_DEFAULT_TITLE = "FRIDAY"


def _same_place(first: WindowOrder, second: WindowOrder) -> bool:
    """두 주문의 자리와 크기가 같은지 봅니다."""
    first_place = (first.left, first.top, first.width, first.height)
    return first_place == (second.left, second.top, second.width, second.height)


class WindowReconciler:
    """떠 있는 창을 주문에 맞추는 쪽."""

    def __init__(
        self, backend: WindowBackend, *, is_ready: Callable[[str], bool] | None = None
    ) -> None:
        """
        @param backend: 창을 실제로 그리는 도구
        @param is_ready: 웹 서버가 떴는지 물어보는 함수. 없으면 확인하지 않고 창을 만듭니다.
        """
        self._backend = backend
        self._is_ready = is_ready
        self._open: dict[str, WindowOrder] = {}
        # 창마다 화면 캡처에서 빼 두었는지. 주문의 값과 달라지면 이미 만든 창에도 입힙니다(UI-12).
        self._capture_excluded: dict[str, bool] = {}
        # 판의 창을 늘 위에 두는지. 창을 그리는 도구의 처음 값과 같습니다(UX-01).
        self._are_panels_on_top = True
        self._is_waiting = False

    @property
    def open_keys(self) -> list[str]:
        """지금 만들어 둔 창의 이름."""
        return list(self._open)

    def apply(self, orders: DisplayOrders) -> None:
        """
        떠 있는 창을 주문에 맞춥니다. 한 창에서 실패해도 나머지는 맞춥니다.

        @param orders: 떠 있어야 할 창 모두
        """
        wanted = {order.key: order for order in orders.windows}

        # 0) 판의 창을 늘 위에 둘지가 달라졌으면 먼저 입힙니다. 새로 만드는 창도 이 값을 따릅니다.
        if orders.are_panels_on_top != self._are_panels_on_top:
            try:
                self._backend.set_panels_on_top(orders.are_panels_on_top)
                self._are_panels_on_top = orders.are_panels_on_top
            except Exception:
                logger.exception("판의 창을 늘 위에 둘지를 바꾸지 못했습니다")

        # 1) 주문에 없는 창은 닫습니다.
        for key in [key for key in self._open if key not in wanted]:
            self._close(key)

        # 2) 새로 만들 창이 있는데 웹 서버가 아직 뜨지 않았으면, 만들 창은 다음 주문으로 미룹니다.
        #    창은 주소를 한 번만 열어서, 지금 열면 오류 화면이 그대로 남습니다.
        can_create = self._can_create(orders)

        # 3) 주문의 창을 하나씩 맞춥니다.
        for order in orders.windows:
            if order.key not in self._open and not can_create:
                continue
            try:
                self._match(order, is_capture_excluded=orders.is_capture_excluded)
            except Exception:
                # 주소에 화면 토큰이 있어 주문의 내용은 남기지 않습니다.
                logger.exception("창을 맞추지 못했습니다: %s", order.key)

    def close(self) -> None:
        """창을 모두 닫습니다."""
        for key in list(self._open):
            self._close(key)

    def _can_create(self, orders: DisplayOrders) -> bool:
        """
        창을 새로 만들어도 되는지 봅니다. 만들 창이 있을 때만 웹 서버에 물어봅니다.

        @param orders: 떠 있어야 할 창 모두
        @returns: 만들어도 되면 True
        """
        has_new = any(order.key not in self._open for order in orders.windows)
        if not has_new or self._is_ready is None or orders.ready_url is None:
            return True
        is_ready = self._is_ready(orders.ready_url)
        # 기다리기 시작할 때와 끝날 때만 한 번씩 남깁니다.
        if not is_ready and not self._is_waiting:
            logger.info("웹 서버가 아직 뜨지 않아 창을 만들지 않고 기다립니다")
        if is_ready and self._is_waiting:
            logger.info("웹 서버가 떠서 창을 만듭니다")
        self._is_waiting = not is_ready
        return is_ready

    def _match(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
        known = self._open.get(order.key)
        # 종류나 주소가 달라졌으면 새로 만듭니다(화면 토큰이 바뀐 경우).
        if known is not None and (known.kind, known.url) != (order.kind, order.url):
            self._close(order.key)
            known = None

        # 처음 보는 창은 감춘 채로 만듭니다.
        if known is None:
            self._backend.create(order, is_capture_excluded=is_capture_excluded)
            known = order.model_copy(update={"is_visible": False})
            self._open[order.key] = known
            self._capture_excluded[order.key] = is_capture_excluded

        # 화면 캡처에서 뺄지가 달라졌으면 만들어 둔 창에 입힙니다(설정 창에서 바꿨을 때).
        if self._capture_excluded.get(order.key) != is_capture_excluded:
            self._backend.set_capture_excluded(order.key, is_capture_excluded)
            self._capture_excluded[order.key] = is_capture_excluded

        # 자리가 달라졌으면 옮깁니다(모니터를 꽂거나 뽑았을 때, 해상도가 바뀌었을 때).
        if not _same_place(known, order):
            self._backend.place(order)

        # 보여야 하는지가 달라졌으면 띄우거나 감춥니다.
        if known.is_visible != order.is_visible:
            self._backend.set_visible(order.key, order.is_visible)
        self._open[order.key] = order

    def _close(self, key: str) -> None:
        self._open.pop(key, None)
        self._capture_excluded.pop(key, None)
        try:
            self._backend.destroy(key)
        except Exception:
            logger.exception("창을 닫지 못했습니다: %s", key)


def serve(lines: Iterable[str], reconciler: WindowReconciler) -> None:
    """
    주문을 한 줄씩 받아 창을 맞춥니다. 줄이 끊기면 창을 모두 닫고 돌아옵니다.

    @param lines: 주문의 줄. 표준 입력이 닫히면 끝납니다.
    @param reconciler: 떠 있는 창을 주문에 맞추는 쪽
    """
    try:
        for line in lines:
            text = line.strip()
            if text == "":
                continue
            try:
                orders = DisplayOrders.model_validate_json(text)
            except ValidationError as error:
                # 받은 글에는 화면 토큰이 있을 수 있어, 어디가 틀렸는지만 남깁니다.
                places = sorted(
                    {".".join(str(part) for part in item["loc"]) for item in error.errors()}
                )
                logger.warning("알아볼 수 없는 주문을 버렸습니다: %s", places)
                continue
            reconciler.apply(orders)
    finally:
        reconciler.close()


def main() -> int:
    """
    표시 창 프로세스를 돌립니다.

    @returns: 끝낼 때의 종료 코드. 이 운영체제에서 창을 띄울 수 없으면 2
    """
    # 주소에 실린 화면 토큰이 창을 그리는 도구의 로그에 찍히더라도 가려지게 합니다(NF-09).
    screen_access = ScreenAccessSettings()
    for token in (screen_access.main_token, screen_access.overlay_token):
        if token is not None:
            register_secret(token.get_secret_value())
    configure_logging("display", LoggingSettings())

    # 창의 제목은 화면을 찍을 때 프라이데이의 창을 알아보는 제목과 같아야 합니다(HST-SCR-01).
    own_titles = AgentScreenSettings().own_window_titles
    host = build_window_host(
        own_titles[0] if own_titles else _DEFAULT_TITLE,
        passes_clicks=AgentDisplaySettings().click_through_enabled,
    )
    if host is None:
        logger.error("이 운영체제에서는 표시 창을 띄울 수 없습니다")
        return 2
    host.run(lambda backend: serve(sys.stdin, WindowReconciler(backend, is_ready=is_web_ready)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
