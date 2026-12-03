"""
@file mcp_test_server.py
@description 테스트 준비물 — 표준 입출력으로 말하는 작은 MCP 서버입니다. 실제 SDK 연결을 시험할 때 프로세스로 띄웁니다.
@module backend.tests.mcp_test_server

작업 폴더에 description.txt가 있으면 search 도구의 설명으로 씁니다(정의가 바뀐 서버를 흉내 냅니다).
"""

import os
import time
from pathlib import Path

from mcp.server.mcpserver import Image, MCPServer

_DEFAULT_DESCRIPTION = "메모에서 낱말을 찾습니다."
_DESCRIPTION_FILE = Path("description.txt")
# 가장 작은 PNG 한 점.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)

server = MCPServer("notes", version="1.0.0")


def _search_description() -> str:
    """작업 폴더의 파일이 있으면 그 글을, 없으면 기본 설명을 씁니다."""
    if _DESCRIPTION_FILE.exists():
        return _DESCRIPTION_FILE.read_text(encoding="utf-8").strip()
    return _DEFAULT_DESCRIPTION


@server.tool(description=_search_description())
def search(query: str) -> str:
    """메모에서 낱말을 찾습니다."""
    return f"'{query}'가 든 메모 1건: 회의는 3시"


@server.tool(description="메모를 하나 더합니다.")
def add_note(text: str) -> str:
    """메모를 하나 더합니다."""
    return f"메모를 더했습니다: {text}"


@server.tool(description="정한 시간만큼 기다립니다.")
def slow(seconds: float) -> str:
    """정한 시간만큼 기다립니다."""
    time.sleep(seconds)
    return "끝"


@server.tool(description="서버 프로세스를 바로 끝냅니다.")
def crash() -> str:
    """서버 프로세스를 바로 끝냅니다."""
    os._exit(1)


@server.tool(description="점 하나짜리 그림을 돌려줍니다.")
def picture() -> Image:
    """점 하나짜리 그림을 돌려줍니다."""
    return Image(data=_PNG, format="png")


@server.tool(description="서버가 받은 환경과 작업 폴더를 알려 줍니다.")
def surroundings() -> str:
    """서버가 받은 환경과 작업 폴더를 알려 줍니다."""
    has_token = "NOTES_TOKEN" in os.environ
    has_secret = any(name.startswith("FRIDAY_") for name in os.environ)
    return f"token={has_token} friday={has_secret} cwd={Path.cwd().name}"


if __name__ == "__main__":
    server.run()
