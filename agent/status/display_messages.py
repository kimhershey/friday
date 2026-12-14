"""
@file display_messages.py
@description 표시 창 관리(HST-STAT-04) — 호스트 에이전트가 표시 창 프로세스에 보내는 주문의 꼴과 창이 여는 주소입니다.
@module agent.status.display_messages

호스트 에이전트는 "지금 떠 있어야 할 창 모두"를 한 줄의 JSON으로 보내고, 표시 창 프로세스가 거기에 맞춥니다.
창이 여는 주소에는 화면 토큰이 실리므로, 주문은 표준 입력으로만 넘기고 로그에 남기지 않습니다(NF-09).
"""

from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field

from agent.status.ports import DisplayWindow, WindowKind

# 웹 서버가 화면 토큰을 받고 쿠키를 심어 화면으로 넘기는 주소(web의 common/server/screenAccess와 같습니다).
SCREEN_SESSION_PATH = "/api/screen-session"
# 웹 서버가 떴는지 물어보는 주소. 작업 실행기의 상태 점검과 같은 곳입니다.
WEB_READY_PATH = "/api/health/live"

# 창의 종류마다 웹 서버에 알리는 화면의 종류와 보기.
_SCREEN_OF_KIND: dict[WindowKind, str] = {
    WindowKind.SCREEN: "main",
    WindowKind.OVERLAY: "overlay",
    WindowKind.VEIL: "overlay",
    # 보조 모니터의 화면은 프라이데이 화면과 같은 것을 읽고 다루므로 같은 화면 토큰을 씁니다.
    WindowKind.SIDE: "main",
    # 판의 창도 프라이데이 화면을 나눠 그린 것이라 같은 화면 토큰을 씁니다.
    WindowKind.PANEL: "main",
}
_VIEW_OF_KIND: dict[WindowKind, str | None] = {
    # 창 안에서는 뒤의 창이 비쳐 보이도록 바탕을 비웁니다.
    WindowKind.SCREEN: "window",
    WindowKind.OVERLAY: None,
    # 주 모니터가 아닌 모니터에는 마크 없이 막만 덮습니다.
    WindowKind.VEIL: "veil",
    # 고른 판과 조작 중인 창의 표시만 그립니다.
    WindowKind.SIDE: "side",
    # 판 하나만 그립니다. 어느 판인지는 주소의 `id`로 알립니다.
    WindowKind.PANEL: "panel",
}
# 판마다 창을 따로 띄울 때 보조 모니터의 화면이 여는 보기. 판은 저마다의 창이 그리므로 조작 중인 창의 표시만 그립니다.
SIDE_MARK_VIEW = "side_mark"
# 판의 창의 이름 앞머리. 뒤에 판의 이름이 붙습니다(panel-chat).
PANEL_KEY_PREFIX = "panel-"


def panel_key(panel_id: str) -> str:
    """
    판의 이름으로 창의 이름을 만듭니다.

    @param panel_id: 판의 이름(shared.domain.display.PANEL_WINDOW_IDS, SIDE_PANEL_WINDOW_IDS)
    @returns: 창의 이름
    """
    return f"{PANEL_KEY_PREFIX}{panel_id}"


class WindowOrder(BaseModel):
    """
    떠 있어야 할 창 하나의 주문.

    @param key: 창을 가리키는 이름
    @param kind: 창의 종류. 입력을 받을지, 늘 위에 둘지가 여기서 정해집니다.
    @param url: 창이 여는 주소. 화면 토큰이 실려 있어 글로 바꿀 때 감춥니다.
    @param left: 왼쪽 끝의 가로 자리(실제 화소)
    @param top: 위쪽 끝의 세로 자리(실제 화소)
    @param width: 너비(실제 화소)
    @param height: 높이(실제 화소)
    @param is_visible: 지금 보여야 하는지
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(min_length=1, max_length=40)
    kind: WindowKind
    url: str = Field(min_length=1, repr=False)
    left: int
    top: int
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    is_visible: bool


class DisplayOrders(BaseModel):
    """
    표시 창 프로세스에 보내는 주문 한 줄.

    @param windows: 떠 있어야 할 창 모두. 여기에 없는 창은 닫습니다.
    @param is_capture_excluded: 막과 마크의 창을 화면 캡처에서 뺄지(UI-10, UI-12)
    @param are_panels_on_top: 판의 창을 늘 다른 창 위에 둘지(UX-01)
    @param ready_url: 웹 서버가 떴는지 물어보는 주소. 창을 새로 만들기 전에 확인합니다. None이면 확인하지 않습니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    windows: tuple[WindowOrder, ...]
    is_capture_excluded: bool = True
    are_panels_on_top: bool = True
    ready_url: str | None = None


class DisplayAddresses:
    """창의 종류마다 여는 주소를 만듭니다."""

    def __init__(
        self,
        *,
        web_base_url: str,
        main_token: str | None,
        overlay_token: str | None,
        uses_panel_windows: bool = False,
    ) -> None:
        """
        @param web_base_url: 웹 서버의 기준 주소
        @param main_token: 프라이데이 화면의 화면 토큰. 화면 토큰을 쓰지 않으면 None
        @param overlay_token: 상태 표시 화면의 화면 토큰. 화면 토큰을 쓰지 않으면 None
        @param uses_panel_windows: 판마다 창을 따로 띄우는지(UX-01~03). 그러면 보조 모니터의 판도 저마다의 창이
            그리므로, 보조 모니터의 화면은 조작 중인 창의 표시만 그립니다.
        """
        self._web_base_url = web_base_url.rstrip("/")
        self._tokens: dict[str, str | None] = {"main": main_token, "overlay": overlay_token}
        self._uses_panel_windows = uses_panel_windows

    @property
    def ready_url(self) -> str:
        """웹 서버가 떴는지 물어보는 주소. 화면 토큰 없이 열립니다."""
        return f"{self._web_base_url}{WEB_READY_PATH}"

    def url_of(self, kind: WindowKind, key: str = "") -> str:
        """
        창이 여는 주소를 만듭니다. 웹 서버가 토큰을 확인하고 화면으로 넘깁니다.

        @param kind: 창의 종류
        @param key: 창의 이름. 판의 창은 여기서 어느 판인지 읽습니다.
        @returns: 화면 토큰이 실린 주소. 로그에 남기지 않습니다.
        """
        screen = _SCREEN_OF_KIND[kind]
        query = {"screen": screen}
        view = _VIEW_OF_KIND[kind]
        # 판마다 창을 따로 띄우면 보조 모니터의 판은 저마다의 창이 그립니다.
        if kind is WindowKind.SIDE and self._uses_panel_windows:
            view = SIDE_MARK_VIEW
        if view is not None:
            query["view"] = view
        if kind is WindowKind.PANEL:
            query["id"] = key.removeprefix(PANEL_KEY_PREFIX)
        token = self._tokens[screen]
        if token is not None:
            query["token"] = token
        return f"{self._web_base_url}{SCREEN_SESSION_PATH}?{urlencode(query)}"

    def order_of(self, window: DisplayWindow) -> WindowOrder:
        """
        떠 있어야 할 창을 주문으로 바꿉니다.

        @param window: 떠 있어야 할 창
        @returns: 여는 주소를 채운 주문
        """
        return WindowOrder(
            key=window.key,
            kind=window.kind,
            url=self.url_of(window.kind, window.key),
            left=window.rect.left,
            top=window.rect.top,
            width=window.rect.width,
            height=window.rect.height,
            is_visible=window.is_visible,
        )
