"""
@file ports.py
@description PC 제어와 조회(HST-CTL) — 명령을 실제로 수행하는 쪽의 약속과 실패를 알리는 오류입니다.
@module agent.control.ports
"""

from typing import Protocol

from shared.protocol.host_control import (
    ControlErrorCode,
    FileChangeData,
    FileCreateArguments,
    FileDeleteArguments,
    FileInspectData,
    FileSearchArguments,
    FileSearchData,
    FileTransferArguments,
    ShellRunArguments,
    ShellRunData,
    SystemStatusData,
)


class ControlError(Exception):
    """명령을 하지 못했을 때의 오류. 까닭은 백엔드를 거쳐 모델과 사용자에게 전해집니다."""

    def __init__(self, code: ControlErrorCode, detail: str) -> None:
        """
        @param code: 까닭의 종류
        @param detail: 사람이 읽는 까닭. 비밀 값은 넣지 않습니다.
        """
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class SystemProbe(Protocol):
    """PC의 상태를 읽는 쪽의 약속(HST-CTL-04)."""

    async def read_status(self, process_limit: int) -> SystemStatusData:
        """
        CPU, 메모리, 디스크, 네트워크, 실행 중인 프로그램의 지금 상태를 읽습니다.

        @param process_limit: 많이 쓰는 순서로 알려 줄 프로그램의 수
        @returns: PC의 지금 상태
        """
        ...


class FileManager(Protocol):
    """
    파일과 폴더를 찾고, 열고, 만들고, 옮기고, 지우는 쪽의 약속(HST-CTL-03).

    경로는 절대 경로이거나 `~`로 시작해야 합니다. 바꾸는 동작은 시스템 폴더를 건드리지 않고,
    이미 있는 것을 덮어쓰지 않습니다. 하지 못하면 `ControlError`를 냅니다.
    """

    async def search(self, arguments: FileSearchArguments) -> FileSearchData:
        """이름으로 파일과 폴더를 찾습니다."""
        ...

    async def inspect(self, path: str) -> FileInspectData:
        """경로가 가리키는 것이 있는지, 폴더인지, 파일이 몇 개인지 알아봅니다. 아무것도 바꾸지 않습니다."""
        ...

    async def open(self, path: str) -> FileChangeData:
        """파일이나 폴더를 기본 프로그램으로 엽니다."""
        ...

    async def create(self, arguments: FileCreateArguments) -> FileChangeData:
        """새 폴더나 글 파일을 만듭니다."""
        ...

    async def move(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 옮기거나 이름을 바꿉니다."""
        ...

    async def copy(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 복사합니다."""
        ...

    async def delete(self, arguments: FileDeleteArguments) -> FileChangeData:
        """파일이나 폴더를 휴지통으로 옮기거나 영구히 지웁니다."""
        ...


class ShellRunner(Protocol):
    """셸 명령을 돌리는 쪽의 약속(HST-CTL-06)."""

    async def run(self, arguments: ShellRunArguments) -> ShellRunData:
        """
        명령을 돌리고 끝날 때까지 기다려 출력과 종료 코드를 돌려줍니다.

        시간이 지나거나 그만두라는 요청을 받으면 명령과 그 명령이 띄운 프로세스를 모두 끝냅니다.

        @raises ControlError: 셸을 찾지 못했거나 폴더가 없어 시작하지 못했을 때
        """
        ...
