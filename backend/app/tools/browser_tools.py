"""
@file browser_tools.py
@description 내장 도구(SVC-BLT-09) — Chrome 창에서 사이트를 열고, 보고, 누르고, 입력하는 도구입니다(WB-06).
@module backend.app.tools.browser_tools

여는 것, 누르는 것, 넣는 것은 가벼운 변경(1등급)에서 시작합니다. 양식 제출과 로그인은 2등급으로 올려
승인을 받고, 결제는 4등급이라 언제나 거부합니다. 규칙은 web_operation_rules에 있습니다.
"""

from typing import Any

from backend.app.ports.web_browser import (
    PageElement,
    PageView,
    WebBlockedError,
    WebBrowserError,
    WebBrowserUnavailableError,
    WebHostNotFoundError,
    WebOfflineError,
)
from backend.app.services.web_operation_rules import (
    click_only_moves_view,
    fill_only_moves_view,
    grade_for_click,
    grade_for_fill,
)
from backend.app.services.web_operation_service import UnseenElementError, WebOperationService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolCapability, ToolGroup

_MAX_URL_CHARACTERS = 2000
_MAX_TEXT_CHARACTERS = 2000
_MAX_TARGET_CHARACTERS = 120
# 모델에 돌려주는 본문의 최대 글자 수. 요소 목록을 함께 주므로 읽기 도구보다 짧게 둡니다.
_MAX_BODY_CHARACTERS = 3000

_OFFLINE = "인터넷에 연결되어 있지 않아 사이트를 열 수 없습니다. 사용자에게 그렇게 알리세요."
_UNAVAILABLE = "Chrome 창을 띄우지 못했습니다. Chrome이 설치되어 있는지 확인이 필요합니다."
_NOT_FOUND = "사이트를 찾지 못했습니다. 주소가 틀렸거나 인터넷이 끊겼습니다."
_FAILED = "하지 못했습니다: {reason}"
_NO_ELEMENT = "그 번호의 요소가 없습니다. browser_look으로 페이지를 다시 보고 번호를 확인하세요."
_NOT_A_FIELD = "{ref}번은 글을 넣는 칸이 아닙니다."
_UNNAMED = "이름 없는 {kind}"
_HIDDEN_TEXT = "(비밀번호는 기록하지 않습니다)"

_KIND_NAMES = {
    "link": "링크",
    "button": "단추",
    "field": "입력 칸",
    "select": "고르는 칸",
    "checkbox": "체크 칸",
}
_ELEMENT_PARAMETER = {
    "type": "integer",
    "description": "요소의 번호. browser_open이나 browser_look이 알려 준 번호입니다.",
    "minimum": 1,
}


_REREAD = "페이지를 다시 읽었습니다. 번호가 새로 매겨졌으니 아래 번호로 다시 고르세요."
# 페이지를 다시 읽어도 소용없는 실패(브라우저가 없거나 인터넷이 끊김, 막힌 주소).
_NOT_RETRYABLE = (
    WebOfflineError,
    WebBrowserUnavailableError,
    WebHostNotFoundError,
    WebBlockedError,
)


def _failure(error: WebBrowserError) -> ToolError:
    """브라우저의 오류를 모델에 돌려줄 말로 바꿉니다."""
    if isinstance(error, WebOfflineError):
        return ToolError(_OFFLINE)
    if isinstance(error, WebBrowserUnavailableError):
        return ToolError(_UNAVAILABLE)
    if isinstance(error, WebHostNotFoundError):
        return ToolError(_NOT_FOUND)
    if isinstance(error, WebBlockedError):
        return ToolError(str(error))
    return ToolError(_FAILED.format(reason=str(error) or "알 수 없는 오류"))


def _shorten(text: str) -> str:
    """활동 기록에 남길 글을 한 줄로 줄입니다."""
    words = " ".join(text.split())
    if len(words) > _MAX_TARGET_CHARACTERS:
        return f"{words[:_MAX_TARGET_CHARACTERS]}…"
    return words


def _name_of(element: PageElement) -> str:
    """요소를 사람이 읽는 이름으로 적습니다(예: 단추 "로그인")."""
    kind = _KIND_NAMES.get(element.kind, element.kind)
    if not element.label:
        return _UNNAMED.format(kind=kind)
    return f'{kind} "{element.label}"'


def _element_line(element: PageElement) -> str:
    """요소 하나를 모델이 읽을 한 줄로 적습니다."""
    marks = []
    if element.is_password:
        marks.append("비밀번호")
    if element.is_search:
        marks.append("검색")
    if element.is_payment:
        marks.append("결제 정보")
    if element.submits:
        marks.append("제출")
    tail = f" ({', '.join(marks)})" if marks else ""
    return f"{element.ref}. {_name_of(element)}{tail}"


# 페이지의 영상이나 소리가 재생 중인지. 영상 링크를 누른 뒤 재생했다고 알려도 되는지 가리는 데 씁니다.
_MEDIA_PLAYING = "재생: 이 페이지에서 영상이나 소리가 재생 중입니다."
_MEDIA_NOT_PLAYING = "재생: 이 페이지의 영상은 재생 중이 아닙니다."


def _page_text(view: PageView) -> str:
    """본 페이지를 모델이 읽을 글로 적습니다. 요소의 번호를 앞에 둡니다."""
    lines = (line.strip() for line in view.text.splitlines())
    body = "\n".join(line for line in lines if line)
    if len(body) > _MAX_BODY_CHARACTERS:
        body = f"{body[:_MAX_BODY_CHARACTERS]}\n(페이지가 길어 앞부분만 적었습니다.)"
    elements = "\n".join(_element_line(element) for element in view.elements) or "(없음)"
    title = view.title.strip() or view.url
    media = ""
    if view.playing_media is True:
        media = f"\n{_MEDIA_PLAYING}"
    elif view.playing_media is False:
        media = f"\n{_MEDIA_NOT_PLAYING}"
    return f"제목: {title}\n주소: {view.url}{media}\n\n[조작할 수 있는 요소]\n{elements}\n\n[본문]\n{body}"


def _output(view: PageView) -> ToolOutput:
    """조작한 뒤의 페이지를 도구의 결과로 만듭니다."""
    return ToolOutput(text=_page_text(view), summary=_shorten(view.title.strip() or view.url))


def _spec(
    name: str, title: str, description: str, parameters: dict[str, Any], grade: PermissionGrade
) -> ToolSpec:
    """Chrome 조작 도구가 함께 쓰는 등록 항목을 만듭니다."""
    return ToolSpec(
        name=name,
        title=title,
        description=description,
        parameters=parameters,
        base_grade=grade,
        group=ToolGroup.BROWSER,
        location=ExecutionLocation.CHROME,
        capabilities=frozenset({ToolCapability.NETWORK}),
        # 페이지의 글은 외부에서 온 내용입니다. 그 안의 지시는 따르지 않습니다(WB-05).
        reads_external=True,
        # 로그인한 페이지의 글이 담길 수 있어 학습 데이터로 모으지 않습니다(TR-13).
        sensitive=True,
        # 여는 주소는 그대로 밖으로 나갑니다. 비밀 값이 든 주소는 게이트웨이가 열지 않습니다.
        outbound_fields=frozenset({"url"}) if "url" in parameters["properties"] else frozenset(),
        secret_fields=frozenset({"text"}) if "text" in parameters["properties"] else frozenset(),
    )


class _BrowserTool(Tool):
    """Chrome 조작 도구의 공통 부분."""

    def __init__(self, *, operations: WebOperationService, spec: ToolSpec) -> None:
        self._operations = operations
        self._spec = spec

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _failure_with_fresh_page(self, error: WebBrowserError) -> ToolOutput:
        """
        누르거나 넣지 못했을 때, 페이지를 다시 읽어 새 번호와 함께 실패를 돌려줍니다.

        실패한 뒤에는 번호를 잊으므로, 다시 읽지 않으면 모델이 옛 번호를 짐작해 거듭 실패합니다.
        다시 읽지 못하면 실패만 알립니다.
        """
        failure = _failure(error)
        if isinstance(error, (*_NOT_RETRYABLE, UnseenElementError)):
            raise failure from error
        try:
            view = await self._operations.look()
        except WebBrowserError:
            raise failure from error
        return ToolOutput(
            text=f"{failure}\n{_REREAD}\n{_page_text(view)}",
            is_error=True,
            summary=_shorten(str(failure)),
            shows_page=True,
        )

    def _element(self, arguments: dict[str, Any]) -> PageElement:
        """인자가 가리키는 요소를 마지막으로 본 페이지에서 찾습니다."""
        element = self._operations.element(int(arguments["element"]))
        if element is None:
            raise ToolError(_NO_ELEMENT)
        return element


class BrowserOpenTool(_BrowserTool):
    """Chrome 창에서 사이트를 여는 도구."""

    def __init__(self, *, operations: WebOperationService) -> None:
        parameters = {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "열 사이트의 주소(http나 https)",
                    "minLength": 1,
                    "maxLength": _MAX_URL_CHARACTERS,
                }
            },
            "required": ["url"],
            "additionalProperties": False,
        }
        description = (
            "사용자가 보는 Chrome 창에서 사이트를 엽니다. 사용자가 사이트를 열어 달라고 하거나, 사이트에서 "
            "누르고 입력해야 하는 일을 할 때 씁니다. 글만 읽으면 되는 일에는 read_web_page를 씁니다. "
            "결과로 페이지의 본문과 조작할 수 있는 요소의 번호를 알려 줍니다. 사이트 안에서 찾을 일이면 "
            "검색 결과 주소를 바로 엽니다(유튜브: https://www.youtube.com/results?search_query=검색어). "
            "유튜브에서 틀어 달라고 하면 검색 결과에서 영상 제목 링크를 누릅니다(사용자가 고르지 않았으면 맨 "
            "위의 영상). 영상 페이지가 열리면 저절로 재생됩니다."
        )
        spec = _spec("browser_open", "사이트 열기", description, parameters, PermissionGrade.LIGHT)
        super().__init__(operations=operations, spec=spec)

    def only_moves_view(self, arguments: dict[str, Any]) -> bool:
        """주소를 여는 것은 보는 화면을 옮기는 일입니다."""
        return True

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 주소를 여는지 적습니다."""
        return ActionSummary(title=self._spec.title, target=_shorten(str(arguments["url"])))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """주소를 열고 페이지를 돌려줍니다."""
        try:
            return _output(await self._operations.open(str(arguments["url"]).strip()))
        except WebBrowserError as error:
            raise _failure(error) from error


class BrowserLookTool(_BrowserTool):
    """Chrome 창에 떠 있는 페이지를 다시 보는 도구."""

    def __init__(self, *, operations: WebOperationService) -> None:
        parameters: dict[str, Any] = {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }
        description = (
            "Chrome 창에 지금 떠 있는 페이지를 다시 읽어, 본문과 조작할 수 있는 요소의 번호를 알려 줍니다. "
            "번호는 볼 때마다 새로 매겨집니다."
        )
        spec = _spec(
            "browser_look", "열린 페이지 보기", description, parameters, PermissionGrade.READ
        )
        super().__init__(operations=operations, spec=spec)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """지금 페이지를 돌려줍니다."""
        try:
            return _output(await self._operations.look())
        except WebBrowserError as error:
            raise _failure(error) from error


class BrowserClickTool(_BrowserTool):
    """Chrome 창의 페이지에서 요소를 누르는 도구."""

    def __init__(self, *, operations: WebOperationService) -> None:
        parameters = {
            "type": "object",
            "properties": {"element": _ELEMENT_PARAMETER},
            "required": ["element"],
            "additionalProperties": False,
        }
        description = (
            "Chrome 창에 떠 있는 페이지에서 링크나 단추를 누릅니다. element에는 browser_open이나 "
            "browser_look이 알려 준 번호를 넣습니다. 양식을 제출하거나, 로그인하거나, 보내거나 지우는 단추는 "
            "사용자의 승인을 받은 뒤에 누르고, 결제 단추는 누르지 않습니다."
        )
        spec = _spec(
            "browser_click", "페이지에서 누르기", description, parameters, PermissionGrade.LIGHT
        )
        super().__init__(operations=operations, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """무엇을 누르는지에 따라 등급을 올립니다."""
        page = self._operations.last_view
        element = self._operations.element(int(arguments["element"]))
        if page is None or element is None:
            return None
        return grade_for_click(element, page)

    def only_moves_view(self, arguments: dict[str, Any]) -> bool:
        """링크로 옮겨 가거나 검색 단추를 누르는 것인지 봅니다."""
        page = self._operations.last_view
        element = self._operations.element(int(arguments["element"]))
        if page is None or element is None:
            return False
        return click_only_moves_view(element, page)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 누르는지 적습니다."""
        element = self._element(arguments)
        page = self._operations.last_view
        return ActionSummary(
            title=self._spec.title,
            target=_shorten(_name_of(element)),
            detail=page.url if page is not None else None,
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """요소를 누르고, 누른 뒤의 페이지를 돌려줍니다."""
        try:
            return _output(await self._operations.click(int(arguments["element"])))
        except WebBrowserError as error:
            return await self._failure_with_fresh_page(error)


class BrowserTypeTool(_BrowserTool):
    """Chrome 창의 페이지에서 입력 칸에 글을 넣는 도구."""

    def __init__(self, *, operations: WebOperationService) -> None:
        parameters = {
            "type": "object",
            "properties": {
                "element": _ELEMENT_PARAMETER,
                "text": {
                    "type": "string",
                    "description": "넣을 글",
                    "maxLength": _MAX_TEXT_CHARACTERS,
                },
                "submit": {
                    "type": "boolean",
                    "description": "넣은 뒤 Enter를 눌러 제출할지. 검색어를 넣고 바로 찾을 때 true로 둡니다.",
                },
            },
            "required": ["element", "text"],
            "additionalProperties": False,
        }
        description = (
            "Chrome 창에 떠 있는 페이지의 입력 칸에 글을 넣습니다. element에는 입력 칸의 번호를 넣습니다. "
            "검색 칸이 아닌 양식을 제출하거나 비밀번호를 넣는 일은 사용자의 승인을 받은 뒤에 하고, "
            "카드 번호 같은 결제 정보는 넣지 않습니다."
        )
        spec = _spec(
            "browser_type", "페이지에 입력하기", description, parameters, PermissionGrade.LIGHT
        )
        super().__init__(operations=operations, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """어디에 넣는지와 제출하는지에 따라 등급을 올립니다."""
        page = self._operations.last_view
        element = self._operations.element(int(arguments["element"]))
        if page is None or element is None:
            return None
        return grade_for_fill(element, page, submit=bool(arguments.get("submit")))

    def only_moves_view(self, arguments: dict[str, Any]) -> bool:
        """검색 칸에 검색어를 넣는 것인지 봅니다."""
        page = self._operations.last_view
        element = self._operations.element(int(arguments["element"]))
        if page is None or element is None:
            return False
        return fill_only_moves_view(element, page, submit=bool(arguments.get("submit")))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 칸에 무엇을 넣는지 적습니다. 비밀번호는 적지 않습니다."""
        element = self._element(arguments)
        if element.kind != "field":
            raise ToolError(_NOT_A_FIELD.format(ref=element.ref))
        typed = _HIDDEN_TEXT if element.is_password else _shorten(str(arguments["text"]))
        return ActionSummary(
            title=self._spec.title, target=_shorten(_name_of(element)), detail=typed
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """칸에 글을 넣고, 넣은 뒤의 페이지를 돌려줍니다."""
        ref = int(arguments["element"])
        try:
            view = await self._operations.fill(
                ref, str(arguments["text"]), submit=bool(arguments.get("submit"))
            )
        except WebBrowserError as error:
            return await self._failure_with_fresh_page(error)
        return _output(view)
