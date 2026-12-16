"""
@file file_tools.py
@description 내장 도구(SVC-BLT-03) — 파일과 폴더를 찾고, 열고, 만들고, 옮기고, 복사하고, 지우는 도구입니다(PC-02).
@module backend.app.tools.file_tools

실제 작업은 호스트 에이전트가 합니다. 여기서는 등급을 올릴 까닭과 승인을 물을 때 보일 요약을 만들고,
결과를 모델이 읽을 글로 적습니다. 등급 규칙은 `backend.app.services.file_operation_rules`에 있습니다.
"""

import re
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from backend.app.services.file_operation_rules import (
    grade_for_change,
    grade_for_delete,
    grade_for_open,
    is_runnable,
)
from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from backend.app.tools.system_tools import format_bytes
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolCapability, ToolGroup
from shared.protocol.host_control import (
    COMMAND_FILES_COPY,
    COMMAND_FILES_CREATE,
    COMMAND_FILES_DELETE,
    COMMAND_FILES_INSPECT,
    COMMAND_FILES_MOVE,
    COMMAND_FILES_OPEN,
    COMMAND_FILES_SEARCH,
    FILE_TEXT_MAX_CHARACTERS,
    PATH_MAX_CHARACTERS,
    FileChangeData,
    FileCreateArguments,
    FileDeleteArguments,
    FileEntry,
    FileInspectData,
    FileKind,
    FilePathArguments,
    FileSearchArguments,
    FileSearchData,
    FileTransferArguments,
)

# 호스트 에이전트에 주는 시간(초). 금방 끝나는 일과, 큰 폴더를 옮기거나 복사하거나 지우는 일.
_QUICK_SECONDS = 10.0
_SEARCH_SECONDS = 15.0
_LONG_SECONDS = 280.0
# 오래 걸리는 도구에 게이트웨이가 주는 시간(초). 호스트 에이전트에 주는 시간보다 길어야 합니다.
_LONG_TOOL_SECONDS = 300.0
_DEFAULT_SEARCH_LIMIT = 20
_MAX_SEARCH_LIMIT = 50
_TIME_FORMAT = "%Y-%m-%d %H:%M"

_PATH_HELP = (
    "드라이브부터 적은 전체 경로. 사용자 폴더는 ~로 적습니다(예: ~/Documents/보고서.docx). "
    "바탕 화면, 문서, 다운로드는 ~/Desktop, ~/Documents, ~/Downloads입니다. "
    "경로를 모르면 짐작하지 말고 find_files로 먼저 찾습니다."
)
_DESTINATION_HELP = (
    "새 경로. 이미 있는 폴더를 적으면 그 안에 같은 이름으로 둡니다. 같은 이름이 있으면 하지 않습니다. "
    "없는 폴더 안에 두려면 먼저 create_folder로 만드세요."
)
_HOST_FAILED = "{action} 못했습니다. {detail}"
_MISSING = "찾을 수 없습니다: {path}"
# 찾는 말도 폴더도 없을 때. 같은 호출을 되풀이하지 않게 고칠 길을 적습니다.
_NOTHING_TO_FIND = (
    "찾을 말(query)도 폴더(folder)도 없습니다. 이름에 든 말을 적거나, 폴더의 목록을 보려면 "
    "folder에 그 폴더의 전체 경로를 적어 다시 부르세요."
)
# 찾는 말 없이 폴더만 주었을 때 그 안의 이름을 모두 찾는 모양.
_EVERYTHING = "*"
# 사용자가 이름으로 말하는 잘 알려진 폴더와 그 경로.
_KNOWN_FOLDERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"바탕\s*화면"), "~/Desktop"),
    (re.compile(r"다운로드"), "~/Downloads"),
    (re.compile(r"내\s*문서|문서\s*폴더"), "~/Documents"),
    (re.compile(r"사진\s*폴더|그림\s*폴더"), "~/Pictures"),
    (re.compile(r"음악\s*폴더"), "~/Music"),
    (re.compile(r"동영상\s*폴더|비디오\s*폴더"), "~/Videos"),
)
# "메모장 열고 써", "켜서 적어"처럼 프로그램을 연 다음 그 창에 적으라는 말.
_OPEN_THEN_WRITE = re.compile(
    r"(?:열고|열어서|켜고|켜서|실행하고|실행해서|띄우고|띄워서).*(?:써|쓰고|쓴|적어|적고|작성|입력)"
)
# 파일로 남기라는 말. 있으면 파일을 만드는 것이 맞을 수 있습니다.
_FILE_WORDS = re.compile(r"파일|저장|\.[A-Za-z0-9]{1,5}\b")
_WRITE_IN_WINDOW = (
    "사용자는 프로그램을 열어 그 창에 적으라고 했고 파일을 만들라고 하지 않았습니다. 파일을 만들지 말고, "
    "열지 않았으면 open_program으로 연 다음 type_text로 적으세요."
)


def _path_parameter(description: str = _PATH_HELP) -> dict[str, Any]:
    return {
        "type": "string",
        "description": description,
        "minLength": 1,
        "maxLength": PATH_MAX_CHARACTERS,
    }


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _file_count_text(count: int, *, is_capped: bool = False) -> str:
    more = " 이상" if is_capped else ""
    return f"파일 {count}개{more}"


class _FileTool(Tool):
    """파일 도구의 공통 부분. 호스트 에이전트에 명령을 보내고 실패를 도구의 오류로 옮깁니다."""

    def __init__(self, *, host: HostControlService, spec: ToolSpec) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param spec: 도구의 등록 항목
        """
        self._host = host
        self._spec = spec

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _ask[ResultT: BaseModel](
        self,
        command: str,
        arguments: BaseModel,
        result_model: type[ResultT],
        *,
        action: str,
        timeout_seconds: float = _QUICK_SECONDS,
    ) -> ResultT:
        """
        호스트 에이전트에 명령을 시키고 결과를 받습니다.

        @param action: 실패했을 때 앞에 붙일 말(예: "파일을 열지")
        @raises ToolError: 호스트 에이전트에 닿지 못했거나 하지 못했다고 답했을 때
        """
        try:
            return await self._host.run(
                command, arguments, result_model, timeout_seconds=timeout_seconds
            )
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(action=action, detail=error.detail)) from error


def _spec(
    name: str,
    title: str,
    description: str,
    parameters: dict[str, Any],
    grade: PermissionGrade,
    *,
    writes: bool = True,
    is_long: bool = False,
    unattended: bool = False,
    sensitive: bool = False,
) -> ToolSpec:
    """파일 도구의 등록 항목을 만듭니다. 찾기만 무인 실행에서 쓸 수 있고, 찾기의 결과만 민감한 것으로 둡니다."""
    return ToolSpec(
        name=name,
        title=title,
        description=description,
        parameters=parameters,
        base_grade=grade,
        group=ToolGroup.FILES,
        location=ExecutionLocation.HOST_AGENT,
        unattended_allowed=unattended,
        capabilities=frozenset({ToolCapability.FILE_WRITE}) if writes else frozenset(),
        timeout_seconds=_LONG_TOOL_SECONDS if is_long else None,
        sensitive=sensitive,
    )


class FindFilesTool(_FileTool):
    """이름으로 파일과 폴더를 찾는 도구."""

    def __init__(self, *, host: HostControlService, timezone: str) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param timezone: 바뀐 시각을 적을 때 쓰는 사용자의 시간대 이름
        """
        parameters = _object(
            {
                "query": {
                    "type": "string",
                    "description": (
                        "이름에 들어 있는 말. 여러 낱말을 적으면 모두 든 이름을 찾습니다. "
                        "*.pdf처럼 모양으로도 찾습니다. 폴더 안의 것을 모두 보려면 비우고 folder만 적습니다."
                    ),
                    "maxLength": 200,
                },
                "folder": _path_parameter(
                    "찾기 시작할 폴더의 전체 경로. 비우면 사용자 폴더(~) 전체에서 찾습니다."
                ),
                "kind": {
                    "type": "string",
                    "enum": [kind.value for kind in FileKind],
                    "description": "file은 파일만, folder는 폴더만, any는 둘 다. 비우면 둘 다입니다.",
                },
                "limit": {
                    "type": "integer",
                    "description": f"돌려줄 결과의 수. 비우면 {_DEFAULT_SEARCH_LIMIT}개입니다.",
                    "minimum": 1,
                    "maximum": _MAX_SEARCH_LIMIT,
                },
            },
            [],
        )
        description = (
            "이 PC에서 이름으로 파일과 폴더를 찾아 전체 경로를 알려 줍니다. 파일의 내용은 읽지 않습니다. "
            "파일을 열거나 옮기거나 지우기 전에 정확한 경로를 알아내는 데 씁니다. "
            "폴더의 목록을 볼 때는 query를 비우고 folder에 그 폴더를 적습니다."
        )
        spec = _spec(
            "find_files",
            "파일 찾기",
            description,
            parameters,
            PermissionGrade.READ,
            writes=False,
            unattended=True,
            # 결과에 이 PC의 파일 이름과 경로가 그대로 담깁니다.
            sensitive=True,
        )
        super().__init__(host=host, spec=spec)
        self._zone = ZoneInfo(timezone)

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        """
        찾는 말도 폴더도 없이 불렀는데 사용자가 잘 알려진 폴더(바탕화면, 다운로드 …)를 말했으면 그 폴더를
        채웁니다. "바탕화면에 있는 파일 목록 보여줘"에 작은 모델은 둘 다 비워 부르곤 합니다.
        """
        if str(arguments.get("query") or "").strip() or str(arguments.get("folder") or "").strip():
            return arguments
        for pattern, folder in _KNOWN_FOLDERS:
            if pattern.search(request_text) is not None:
                return {**arguments, "folder": folder}
        return arguments

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 찾는지 적습니다. 찾는 말이 없으면 목록을 볼 폴더를 적습니다."""
        query = str(arguments.get("query") or "").strip()
        target = query or str(arguments.get("folder") or "")
        return ActionSummary(title=self._spec.title, target=target)

    def _line(self, index: int, entry: FileEntry) -> str:
        """찾은 것 하나를 한 줄로 적습니다."""
        changed = entry.modified_at.astimezone(self._zone).strftime(_TIME_FORMAT)
        if entry.is_folder:
            return f"{index}. [폴더] {entry.path} (바뀐 때 {changed})"
        return f"{index}. {entry.path} ({format_bytes(entry.size_bytes)}, 바뀐 때 {changed})"

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 찾게 하고 목록을 돌려줍니다. 찾는 말 없이 폴더만 주면 그 안을 모두 보입니다."""
        query = str(arguments.get("query") or "").strip()
        folder = str(arguments.get("folder") or "").strip() or None

        # 찾는 말도 폴더도 없으면 사용자 폴더 전체를 늘어놓게 되므로 하지 않고 고칠 길을 알립니다.
        if not query and folder is None:
            return ToolOutput(text=_NOTHING_TO_FIND, is_error=True)
        request = FileSearchArguments(
            query=query or _EVERYTHING,
            root=folder,
            kind=FileKind(arguments.get("kind") or FileKind.ANY),
            limit=int(arguments.get("limit") or _DEFAULT_SEARCH_LIMIT),
        )
        found = await self._ask(
            COMMAND_FILES_SEARCH,
            request,
            FileSearchData,
            action="파일을 찾지",
            timeout_seconds=_SEARCH_SECONDS,
        )

        more = ""
        if found.is_truncated:
            more = "\n더 있을 수 있습니다. 찾는 말을 좁히거나 폴더를 정해 다시 찾으세요."
        if not found.items:
            text = f'"{request.query}"에 맞는 이름을 찾지 못했습니다(찾은 곳: {found.root}).{more}'
            return ToolOutput(text=text, summary="0건")
        lines = [self._line(index, entry) for index, entry in enumerate(found.items, start=1)]
        text = f"[찾은 곳] {found.root}\n" + "\n".join(lines) + more
        return ToolOutput(text=text, summary=f"{len(found.items)}건")


class OpenPathTool(_FileTool):
    """파일이나 폴더를 기본 프로그램으로 여는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "파일이나 폴더를 이 PC의 기본 프로그램으로 엽니다(문서는 문서 프로그램, 폴더는 파일 탐색기). "
            "프로그램이나 스크립트 파일은 사용자의 승인을 받은 뒤 엽니다."
        )
        parameters = _object({"path": _path_parameter()}, ["path"])
        spec = _spec(
            "open_path", "파일 열기", description, parameters, PermissionGrade.LIGHT, writes=False
        )
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """프로그램이나 스크립트를 여는 것이면 승인을 받게 올립니다."""
        return grade_for_open(str(arguments["path"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 여는지 적습니다."""
        path = str(arguments["path"])
        impact = "프로그램이나 스크립트가 실행됩니다." if is_runnable(path) else None
        return ActionSummary(title=self._spec.title, target=path, impact=impact)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 열게 합니다."""
        opened = await self._ask(
            COMMAND_FILES_OPEN,
            FilePathArguments(path=str(arguments["path"])),
            FileChangeData,
            action="열지",
        )
        return ToolOutput(text=f"열었습니다: {opened.path}", summary="열림")


class CreateFolderTool(_FileTool):
    """새 폴더를 만드는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "새 폴더를 만듭니다. 위의 폴더가 없으면 함께 만듭니다. 이미 있으면 만들지 않습니다."
        )
        parameters = _object({"path": _path_parameter()}, ["path"])
        spec = _spec("create_folder", "폴더 만들기", description, parameters, PermissionGrade.LIGHT)
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """시스템 폴더면 금지로, 자동 실행 자리면 승인으로 올립니다."""
        return grade_for_change(str(arguments["path"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어디에 만드는지 적습니다."""
        return ActionSummary(title=self._spec.title, target=str(arguments["path"]))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 폴더를 만들게 합니다."""
        made = await self._ask(
            COMMAND_FILES_CREATE,
            FileCreateArguments(path=str(arguments["path"]), is_folder=True),
            FileChangeData,
            action="폴더를 만들지",
        )
        return ToolOutput(text=f"폴더를 만들었습니다: {made.path}", summary="만듦")


class CreateTextFileTool(_FileTool):
    """글이 든 새 파일을 만드는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "글이 든 새 파일을 만듭니다. 사용자가 파일로 만들거나 저장해 달라고 할 때 씁니다. "
            "'메모장 열고 ○○라고 써 줘'처럼 프로그램 창에 적는 일에는 쓰지 않고 type_text를 씁니다. "
            "이미 있는 파일은 덮어쓰지 않습니다. 확장자까지 적습니다(예: .txt, .md)."
        )
        parameters = _object(
            {
                "path": _path_parameter(),
                "text": {
                    "type": "string",
                    "description": "파일에 넣을 글.",
                    "maxLength": FILE_TEXT_MAX_CHARACTERS,
                },
            },
            ["path", "text"],
        )
        spec = _spec(
            "create_text_file", "파일 만들기", description, parameters, PermissionGrade.LIGHT
        )
        super().__init__(host=host, spec=spec)

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        "메모장 열고 ○○라고 써 줘"처럼 창에 적으라는 말에 파일을 만들려 하면 돌려보냅니다.

        작은 모델은 이때 바탕 화면에 "할일목록.txt" 같은 파일을 만들고 "메모장 파일이 생성되었습니다"라고
        답하곤 합니다. 사용자가 파일이나 저장을 말했으면 따지지 않습니다.
        """
        if _OPEN_THEN_WRITE.search(request_text) is None:
            return None
        if _FILE_WORDS.search(request_text) is not None:
            return None
        return _WRITE_IN_WINDOW

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """시스템 폴더면 금지로, 자동 실행 자리면 승인으로 올립니다."""
        return grade_for_change(str(arguments["path"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어디에 만드는지 적습니다."""
        return ActionSummary(title=self._spec.title, target=str(arguments["path"]))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 파일을 만들게 합니다."""
        made = await self._ask(
            COMMAND_FILES_CREATE,
            FileCreateArguments(path=str(arguments["path"]), text=str(arguments["text"])),
            FileChangeData,
            action="파일을 만들지",
        )
        return ToolOutput(text=f"파일을 만들었습니다: {made.path}", summary="만듦")


def _transfer_parameters() -> dict[str, Any]:
    return _object(
        {"source": _path_parameter(), "destination": _path_parameter(_DESTINATION_HELP)},
        ["source", "destination"],
    )


def _transfer_target(arguments: dict[str, Any]) -> str:
    return f"{arguments['source']} → {arguments['destination']}"


def _transfer_arguments(arguments: dict[str, Any]) -> FileTransferArguments:
    return FileTransferArguments(
        source=str(arguments["source"]), destination=str(arguments["destination"])
    )


class MovePathTool(_FileTool):
    """파일이나 폴더를 옮기거나 이름을 바꾸는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "파일이나 폴더를 다른 자리로 옮기거나 이름을 바꿉니다. 이름만 바꿀 때는 같은 폴더의 "
            "새 이름을 새 경로로 적습니다. 이미 있는 것은 덮어쓰지 않습니다."
        )
        spec = _spec(
            "move_path",
            "파일 옮기기",
            description,
            _transfer_parameters(),
            PermissionGrade.LIGHT,
            is_long=True,
        )
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """원래 자리나 새 자리가 시스템 폴더면 금지로, 자동 실행 자리면 승인으로 올립니다."""
        return grade_for_change(str(arguments["source"]), str(arguments["destination"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 어디로 옮기는지 적습니다."""
        return ActionSummary(title=self._spec.title, target=_transfer_target(arguments))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 옮기게 합니다."""
        moved = await self._ask(
            COMMAND_FILES_MOVE,
            _transfer_arguments(arguments),
            FileChangeData,
            action="옮기지",
            timeout_seconds=_LONG_SECONDS,
        )
        count = _file_count_text(moved.file_count)
        return ToolOutput(text=f"옮겼습니다: {moved.path} ({count})", summary=count)


class CopyPathTool(_FileTool):
    """파일이나 폴더를 복사하는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = "파일이나 폴더를 복사합니다. 폴더는 그 안의 것까지 복사합니다. 이미 있는 것은 덮어쓰지 않습니다."
        spec = _spec(
            "copy_path",
            "파일 복사",
            description,
            _transfer_parameters(),
            PermissionGrade.LIGHT,
            is_long=True,
        )
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """새 자리가 시스템 폴더면 금지로, 자동 실행 자리면 승인으로 올립니다. 읽는 쪽은 보지 않습니다."""
        return grade_for_change(str(arguments["destination"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 어디로 복사하는지 적습니다."""
        return ActionSummary(title=self._spec.title, target=_transfer_target(arguments))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 복사하게 합니다."""
        copied = await self._ask(
            COMMAND_FILES_COPY,
            _transfer_arguments(arguments),
            FileChangeData,
            action="복사하지",
            timeout_seconds=_LONG_SECONDS,
        )
        count = _file_count_text(copied.file_count)
        return ToolOutput(text=f"복사했습니다: {copied.path} ({count})", summary=count)


def _delete_impact(found: FileInspectData, *, permanent: bool) -> str:
    """지우면 무엇이 어떻게 되는지 적습니다."""
    what = "파일을"
    if found.is_folder:
        count = _file_count_text(found.file_count, is_capped=found.is_count_capped)
        particle = "을" if found.is_count_capped else "를"
        what = f"폴더와 그 안의 {count}{particle}"
    if permanent:
        return f"{what} 영구히 지웁니다. 되돌릴 수 없습니다."
    return f"{what} 휴지통으로 옮깁니다. 휴지통에서 되살릴 수 있습니다."


class DeletePathTool(_FileTool):
    """파일이나 폴더를 지우는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "파일이나 폴더를 지웁니다. 기본은 휴지통으로 옮기는 것이고 사용자의 승인을 받은 뒤 합니다. "
            "permanent는 사용자가 영구히 지우라고 분명히 말했을 때만 true로 둡니다."
        )
        parameters = _object(
            {
                "path": _path_parameter(),
                "permanent": {
                    "type": "boolean",
                    "description": "휴지통을 거치지 않고 영구히 지울지. 비우면 휴지통으로 옮깁니다.",
                },
            },
            ["path"],
        )
        spec = _spec(
            "delete_path",
            "파일 지우기",
            description,
            parameters,
            PermissionGrade.REVERSIBLE,
            is_long=True,
        )
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """시스템 폴더면 금지로, 영구히 지우는 것이면 되돌릴 수 없는 변경으로 올립니다."""
        return grade_for_delete(str(arguments["path"]), permanent=bool(arguments.get("permanent")))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """지울 것이 무엇이고 파일이 몇 개인지 알아보고 적습니다. 아무것도 바꾸지 않습니다."""
        path = str(arguments["path"])
        found = await self._ask(
            COMMAND_FILES_INSPECT,
            FilePathArguments(path=path),
            FileInspectData,
            action="지울 것을 알아보지",
        )
        if not found.exists:
            raise ToolError(_MISSING.format(path=found.path))
        impact = _delete_impact(found, permanent=bool(arguments.get("permanent")))
        return ActionSummary(title=self._spec.title, target=found.path, impact=impact)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 지우게 합니다."""
        permanent = bool(arguments.get("permanent"))
        deleted = await self._ask(
            COMMAND_FILES_DELETE,
            FileDeleteArguments(path=str(arguments["path"]), permanent=permanent),
            FileChangeData,
            action="지우지",
            timeout_seconds=_LONG_SECONDS,
        )
        count = _file_count_text(deleted.file_count)
        how = "영구히 지웠습니다" if permanent else "휴지통으로 옮겼습니다"
        return ToolOutput(text=f"{how}: {deleted.path} ({count})", summary=count)
