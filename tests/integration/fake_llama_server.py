"""
@file fake_llama_server.py
@description 통합 테스트용 가짜 llama.cpp 서버 — 실제 서버와 같은 인자를 받아 상태 확인과 대화 요청에 답합니다.
@module tests.integration.fake_llama_server

작업 실행기가 만든 실행 방법으로 따로 띄우는 프로그램입니다. 모델 파일이 GGUF가 아니거나 올리지 못하는
파일이라는 표식이 들어 있으면 바로 끝납니다. 표준 라이브러리만 씁니다.
"""

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_GGUF_MAGIC = b"GGUF"

# 테스트가 파일 끝에 넣어, 서버가 올리다 실패하는 모델을 흉내 내는 표식.
UNLOADABLE_MARK = b"FAKE-UNLOADABLE"


def _chunk(delta: dict[str, Any], finish_reason: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}


def _answer_chunks(alias: str, request: dict[str, Any]) -> list[dict[str, Any]]:
    """요청에 도구가 있으면 도구를 부르고, 없으면 한국어로 답하는 조각들을 만듭니다."""
    usage = {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 12}}
    if request.get("tools"):
        name = request["tools"][0]["function"]["name"]
        call = {"index": 0, "id": "call_1", "function": {"name": name, "arguments": "{}"}}
        return [_chunk({"tool_calls": [call]}), _chunk({}, "tool_calls"), usage]

    turns = len(request.get("messages", []))
    return [
        _chunk({"role": "assistant", "content": "안녕하세요. "}),
        _chunk({"content": f"모델 {alias}입니다. 받은 메시지는 {turns}개입니다."}),
        _chunk({}, "stop"),
        usage,
    ]


def _build_handler(alias: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        """상태 확인, 올라간 모델 목록, 대화 요청에만 답합니다."""

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return None

        def _send_json(self, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json({"status": "ok"})
                return
            # 실제 서버처럼 올라가 있는 모델을 별칭으로 알려 줍니다. 백엔드가 이 값으로 준비됐는지 봅니다.
            if self.path == "/v1/models":
                self._send_json({"object": "list", "data": [{"id": alias, "object": "model"}]})
                return
            self.send_error(404)

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            request = json.loads(self.rfile.read(length))

            # 실제 서버처럼 조각을 SSE로 흘려보냅니다.
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in _answer_chunks(alias, request):
                line = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                self.wfile.write(line.encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    return Handler


def main() -> int:
    """인자를 읽어 모델 파일을 확인하고 서버를 띄웁니다."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--alias", required=True)
    parser.add_argument("--ctx-size", type=int, required=True)
    arguments, _others = parser.parse_known_args()

    # 모델 파일을 올리지 못하면 실제 서버처럼 바로 끝납니다.
    model_path = Path(arguments.model)
    if not model_path.is_file():
        return 1
    content = model_path.read_bytes()
    if content[:4] != _GGUF_MAGIC or UNLOADABLE_MARK in content:
        return 1

    server = ThreadingHTTPServer((arguments.host, arguments.port), _build_handler(arguments.alias))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
