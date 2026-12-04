"""
@file database_dump.py
@description 인터페이스(CMN-PORT-02) — DB 전체를 파일로 떠 내고 되살리는 약속입니다(NF-19).
@module shared.ports.database_dump

구현은 `shared/backup/`의 어댑터가 맡습니다. 바깥 프로그램(pg_dump, pg_restore)은 그 어댑터만 부릅니다(규칙 7).
"""

from pathlib import Path
from typing import Protocol


class DatabaseDumpError(Exception):
    """
    DB를 떠 내거나 되살리지 못했을 때의 오류.

    @param detail: 개발자용 설명. 접속 정보와 비밀 값은 넣지 않습니다.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class DatabaseDumper(Protocol):
    """DB 전체를 파일 하나로 떠 내고 되살리는 일."""

    async def dump(self, target: Path) -> None:
        """
        DB 전체를 파일로 떠 냅니다.

        @param target: 만들 파일의 위치
        @raises DatabaseDumpError: 떠 내지 못했을 때
        """
        ...

    async def restore(self, source: Path) -> None:
        """
        떠 낸 파일로 DB를 되살립니다. 같은 이름의 테이블은 지우고 다시 만듭니다.

        @param source: 떠 낸 파일의 위치
        @raises DatabaseDumpError: 되살리지 못했을 때
        """
        ...

    async def ensure_restorable(self) -> None:
        """
        되살릴 수 있는 형편인지 DB에 손대기 전에 확인합니다.

        @raises DatabaseDumpError: 되살리는 프로그램이 없거나 DB 서버와 판이 맞지 않을 때
        """
        ...
