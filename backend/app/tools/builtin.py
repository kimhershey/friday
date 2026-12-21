"""
@file builtin.py
@description 내장 도구(SVC-BLT) — 백엔드가 뜰 때 등록부에 넣을 내장 도구의 목록을 만듭니다.
@module backend.app.tools.builtin

목록의 순서가 모델에 알려 주는 순서입니다. 순서를 바꾸면 추론 서버의 캐시가 어긋나므로 새 도구는 뒤에 더합니다.
나머지 PC 제어 도구와 MCP 도구는 이후 묶음에서 여기에 더합니다.
"""

from backend.app.services.conversation_search_service import ConversationSearchService
from backend.app.services.display_service import DisplayService
from backend.app.services.document_service import DocumentService
from backend.app.services.feedback_service import FeedbackService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.memory_service import MemoryService
from backend.app.services.procedure_service import ProcedureService
from backend.app.services.schedule_service import ScheduleService
from backend.app.services.screen_operation_service import ScreenOperationService
from backend.app.services.screen_service import ScreenService
from backend.app.services.system_overview_service import SystemOverviewService
from backend.app.services.voice_output_service import VoiceOutputService
from backend.app.services.web_operation_service import WebOperationService
from backend.app.services.web_service import WebService
from backend.app.tools.app_tools import (
    ArrangeWindowTool,
    CloseProgramTool,
    ControlMediaTool,
    ListProgramsTool,
    OpenProgramTool,
    SwitchToProgramTool,
)
from backend.app.tools.base import Tool
from backend.app.tools.browser_tools import (
    BrowserClickTool,
    BrowserLookTool,
    BrowserOpenTool,
    BrowserTypeTool,
)
from backend.app.tools.clock_tools import CurrentTimeTool
from backend.app.tools.conversation_tools import SearchConversationsTool
from backend.app.tools.display_tools import (
    DisplayOptions,
    MoveFridayScreenTool,
    QuitFridayTool,
    SetListeningTool,
    SetScreenModeTool,
    ShowWindowTool,
)
from backend.app.tools.document_tools import ReadDocumentTool
from backend.app.tools.feedback_tools import RateLastAnswerTool
from backend.app.tools.file_tools import (
    CopyPathTool,
    CreateFolderTool,
    CreateTextFileTool,
    DeletePathTool,
    FindFilesTool,
    MovePathTool,
    OpenPathTool,
)
from backend.app.tools.math_tools import CalculateTool
from backend.app.tools.memory_tools import DeleteMemoryTool, SaveMemoryTool, SearchMemoriesTool
from backend.app.tools.power_tools import ControlPowerTool, UnfinishedJobs
from backend.app.tools.procedure_tools import (
    DeleteProcedureTool,
    GetProceduresTool,
    RunProcedureTool,
    SaveProcedureTool,
)
from backend.app.tools.schedule_tools import (
    CreateScheduleTool,
    DeleteScheduleTool,
    ListSchedulesTool,
    UpdateScheduleTool,
)
from backend.app.tools.screen_tools import LookAtScreenTool, OperateScreenTool
from backend.app.tools.settings_tools import ChangeSystemSettingTool, GetSystemSettingsTool
from backend.app.tools.shell_tools import RunShellCommandTool
from backend.app.tools.speech_tools import SetSpeechStyleTool
from backend.app.tools.system_tools import SystemStatusTool
from backend.app.tools.text_tools import ReadClipboardTool, TypeTextTool, WriteClipboardTool
from backend.app.tools.web_tools import ReadWebPageTool, WebSearchTool
from shared.config.settings import DocumentSettings, ScreenSettings


def create_builtin_tools(
    *,
    memory: MemoryService,
    feedback: FeedbackService,
    web: WebService,
    operations: WebOperationService,
    host: HostControlService,
    display: DisplayService,
    voice_output: VoiceOutputService,
    overview: SystemOverviewService,
    schedules: ScheduleService,
    procedures: ProcedureService,
    history: ConversationSearchService,
    jobs: UnfinishedJobs | None = None,
    display_options: DisplayOptions | None = None,
    timezone: str,
) -> list[Tool]:
    """
    내장 도구를 만들어 등록할 순서대로 내줍니다.

    @param memory: 장기 기억 서비스
    @param feedback: 답의 평가를 남기는 서비스
    @param web: 웹 검색과 페이지 읽기 서비스
    @param operations: Chrome 창을 조작하는 서비스
    @param host: 호스트 에이전트에 PC 제어와 조회 명령을 보내는 서비스
    @param display: 프라이데이 화면의 모드와 기능 창을 맡는 서비스
    @param voice_output: 말하는 속도와 음량의 서비스
    @param overview: 운영 모드와 GPU 메모리를 읽는 서비스
    @param schedules: 알람과 예약 서비스
    @param procedures: 저장한 절차의 서비스
    @param history: 지난 대화 찾기 서비스
    @param jobs: 끝나지 않은 작업을 읽는 서비스. PC를 끄기 전에 하던 작업을 알립니다.
    @param display_options: 표시 창의 설정 서비스. 있으면 프라이데이 화면을 다른 모니터로 옮기는 도구를 더합니다.
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @returns: 내장 도구의 목록
    """
    tools: list[Tool] = [
        CurrentTimeTool(default_timezone=timezone),
        SearchMemoriesTool(memory=memory),
        SaveMemoryTool(memory=memory),
        DeleteMemoryTool(memory=memory),
        WebSearchTool(web=web, timezone=timezone),
        ReadWebPageTool(web=web),
        BrowserOpenTool(operations=operations),
        BrowserLookTool(operations=operations),
        BrowserClickTool(operations=operations),
        BrowserTypeTool(operations=operations),
        SystemStatusTool(host=host, overview=overview),
        FindFilesTool(host=host, timezone=timezone),
        OpenPathTool(host=host),
        CreateFolderTool(host=host),
        CreateTextFileTool(host=host),
        MovePathTool(host=host),
        CopyPathTool(host=host),
        DeletePathTool(host=host),
        RunShellCommandTool(host=host),
        ListProgramsTool(host=host),
        OpenProgramTool(host=host),
        SwitchToProgramTool(host=host),
        CloseProgramTool(host=host),
        ArrangeWindowTool(host=host),
        ControlMediaTool(host=host),
        GetSystemSettingsTool(host=host),
        ChangeSystemSettingTool(host=host),
        ControlPowerTool(host=host, schedules=schedules, jobs=jobs),
        TypeTextTool(host=host),
        ReadClipboardTool(host=host),
        WriteClipboardTool(host=host),
        ListSchedulesTool(schedules=schedules),
        CreateScheduleTool(schedules=schedules),
        UpdateScheduleTool(schedules=schedules),
        DeleteScheduleTool(schedules=schedules),
        RunProcedureTool(procedures=procedures),
        GetProceduresTool(procedures=procedures),
        SaveProcedureTool(procedures=procedures),
        DeleteProcedureTool(procedures=procedures),
        RateLastAnswerTool(feedback=feedback),
        SetScreenModeTool(display=display),
        ShowWindowTool(display=display),
        SetListeningTool(host=host),
        QuitFridayTool(host=host),
        SetSpeechStyleTool(voice_output=voice_output),
        SearchConversationsTool(history=history, timezone=timezone),
        CalculateTool(),
    ]
    if display_options is not None:
        # 프라이데이 화면을 여닫는 도구 바로 뒤에 둡니다.
        at = next(index for index, tool in enumerate(tools) if isinstance(tool, SetScreenModeTool))
        tools.insert(at + 1, MoveFridayScreenTool(options=display_options))
    return tools


def create_document_tools(*, documents: DocumentService, settings: DocumentSettings) -> list[Tool]:
    """
    그림 파일과 PDF를 읽는 내장 도구를 만들어 내줍니다.

    이 도구도 자리의 모델을 부르므로, 자리 서비스가 생긴 뒤에 따로 더합니다.

    @param documents: 그림 파일과 PDF에서 글을 읽는 서비스
    @param settings: 그림 파일과 PDF 읽기의 한도
    @returns: 내장 도구의 목록
    """
    return [ReadDocumentTool(documents=documents, timeout_seconds=settings.timeout_seconds)]


def create_screen_tools(
    *, screen: ScreenService, operation: ScreenOperationService, settings: ScreenSettings
) -> list[Tool]:
    """
    화면을 보고 조작하는 내장 도구를 만들어 등록할 순서대로 내줍니다.

    이 도구들은 자리의 모델을 부릅니다. 자리 서비스는 도구 게이트웨이가 생긴 뒤에 만들어지므로,
    나머지 내장 도구를 등록한 뒤에 따로 더합니다.

    @param screen: 화면을 찍고 읽는 서비스
    @param operation: 화면을 보며 한 동작씩 수행하는 서비스
    @param settings: 화면 보기와 화면 조작의 한도
    @returns: 내장 도구의 목록
    """
    return [
        LookAtScreenTool(screen=screen),
        OperateScreenTool(
            operation=operation,
            max_actions=settings.max_actions,
            timeout_seconds=settings.operate_timeout_seconds,
        ),
    ]
