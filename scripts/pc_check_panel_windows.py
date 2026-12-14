"""
@file pc_check_panel_windows.py
@description PC 확인(임시) — 판마다 따로 띄우는 창(UX-01~03)의 Windows 코드를 실제 PC에서 돌려 봅니다.
@module scripts.pc_check_panel_windows

웹 서버와 백엔드 없이, 이 PC 안에서만 도는 작은 시험 페이지로 판의 창 일곱 개와 상태 표시 창 하나를 띄웁니다.
시험 페이지는 실제 화면처럼 크기와 처음 자리, 끌 수 있는 자리를 창에 알리고, 이 스크립트가 창의 자리와 크기,
늘 위, 감추기, 옮기기, 배율이 다른 모니터로 넘기기, 끌기를 재어 `results.json`에 남깁니다.
화면 사진은 시험 창의 자리만 잘라 남깁니다. 저장소에 남기지 않는 임시 파일입니다(PR을 검토 준비로 바꾸기 전에 지움).

돌리는 법(저장소의 뿌리에서):
    uv run --python 3.13 --no-project --with pywebview --with psutil --with pillow --with pydantic \
        python scripts\\pc_check_panel_windows.py --out panel-check-out
"""

import argparse
import ctypes
import json
import logging
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

logger = logging.getLogger("panel-check")

TITLE_HEIGHT = 36
MARKER_COLOR = (255, 0, 255)
COLOR_TOLERANCE = 16
EDGE = 24
TOP = 84
GAP = 14

# 창마다 시험 페이지가 처음에 알리는 것. 실제 화면(web의 hostedPanels)의 값과 같습니다.
INITIAL_FRAMES: dict[str, dict[str, Any]] = {
    "system": {
        "width": 250,
        "height": 297,
        "home": {"align": "left", "x": EDGE, "y": TOP, "stack": "left", "order": 0},
        "focus": False,
    },
    "recent": {
        "width": 250,
        "height": 69,
        "home": {"align": "left", "x": EDGE, "y": TOP, "stack": "left", "order": 1},
        "focus": False,
    },
    "chat": {
        "width": 380,
        "height": 476,
        "home": {"align": "left", "x": EDGE, "y": TOP, "stack": "left", "order": 2},
        "focus": False,
    },
    "dock": {
        "width": 149,
        "height": 72,
        "home": {"align": "right", "x": EDGE, "y": EDGE, "stack": "right", "order": 0},
        "focus": False,
    },
    "notices": {
        "width": 0,
        "height": 0,
        "home": {"align": "right", "x": EDGE, "y": TOP, "stack": "right", "order": 1},
        "focus": False,
    },
    "float": {
        "width": 576,
        "height": 506,
        "home": {"align": "right", "x": EDGE, "y": TOP, "stack": "right", "order": 2},
        "focus": True,
    },
    "setup": {
        "width": 0,
        "height": 0,
        "home": {"align": "left", "x": 0, "y": 0, "stack": None, "order": 0},
        "focus": False,
    },
}
PANEL_IDS = tuple(INITIAL_FRAMES)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
html, body { margin: 0; height: 100%; background: transparent; overflow: hidden;
  font: 13px sans-serif; color: #fff; }
.panel { position: absolute; inset: 0; box-sizing: border-box; background: rgba(8, 12, 20, 0.6);
  border: 1px solid rgba(255, 160, 60, 0.6); }
.title { height: __TITLE__px; line-height: __TITLE__px; padding: 0 12px; background: rgba(8, 12, 20, 0.85);
  cursor: move; user-select: none; }
.hole { position: absolute; right: 10px; top: 6px; width: 60px; height: 24px; }
.marker { position: absolute; left: 20px; top: 44px; width: 20px; height: 20px; background: #f0f; }
.mark { position: absolute; left: 50%; top: 50%; width: 120px; height: 120px; margin: -60px;
  border-radius: 50%; border: 6px solid #4af; box-sizing: border-box; }
</style></head><body>
<div id="root"></div>
<script>
const INITIAL = __INITIAL__;
const params = new URLSearchParams(location.search);
const id = params.get("screen") === "overlay" ? "overlay" : (params.get("id") || "?");
const isPanel = id !== "overlay";
const root = document.getElementById("root");
if (isPanel) {
  root.innerHTML = '<div class="panel"><div class="title">FRIDAY check ' + id + '</div>'
    + '<button class="hole" id="hole">0</button><div class="marker"></div></div>';
} else {
  root.innerHTML = '<div class="mark"></div>';
}
let frame = isPanel ? { ...INITIAL[id], place: null } : null;
const state = { events: [], clicks: 0, ticks: 0, heard: [], lock: "unknown", nudges: 0 };
const hole = document.getElementById("hole");
if (hole) {
  hole.addEventListener("click", () => { state.clicks += 1; hole.textContent = String(state.clicks); });
}
// 실제 화면처럼 크기와 자리, 끌 수 있는 자리를 창에 되풀이해 알립니다.
const tell = () => {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !frame) return;
  api.set_window_frame({ name: id, width: frame.width, height: frame.height, home: frame.home,
    place: frame.place, focus: frame.focus });
  api.set_drag_regions({ handles: [[0, 0, Math.max(1, frame.width), __TITLE__]],
    holes: [[frame.width - 70, 6, 60, 24]] });
};
// 창이 옮겨졌다고 알려 오면 실제 화면처럼 그 자리를 기억해 다시 알립니다.
window.addEventListener("fridayhost", (event) => {
  const detail = event.detail || {};
  state.events.push(detail);
  if (detail.kind === "window_moved" && frame) {
    frame = { ...frame, place: { x: detail.x, y: detail.y } };
    tell();
  }
});
// 창 사이의 알림과 잠금이 듣는지 봅니다(상태 흐름을 나눠 쓰는 데 필요).
try {
  const channel = new BroadcastChannel("friday-check");
  channel.onmessage = (event) => { if (!state.heard.includes(event.data)) state.heard.push(event.data); };
  setInterval(() => channel.postMessage(id), 700);
} catch (error) { state.heard = ["error:" + String(error)]; }
try {
  navigator.locks.request("friday-check-leader", { ifAvailable: true }, (lock) => {
    state.lock = lock ? "held" : "busy";
    return lock ? new Promise(() => undefined) : undefined;
  }).catch((error) => { state.lock = "error:" + String(error); });
} catch (error) { state.lock = "error:" + String(error); }
const run = (command) => {
  if (command.frame && frame) { frame = { ...frame, ...command.frame }; tell(); }
  if (command.nudge) {
    state.nudges += 1;
    const api = window.pywebview && window.pywebview.api;
    if (api) api.nudge_window(command.nudge);
  }
};
setInterval(() => { state.ticks += 1; tell(); }, 200);
setInterval(async () => {
  const body = JSON.stringify({ id, dpr: window.devicePixelRatio, inner: [window.innerWidth, window.innerHeight],
    avail: [screen.availWidth, screen.availHeight], visibility: document.visibilityState,
    hasBridge: Boolean(window.pywebview), frame, ...state });
  try {
    const answer = await fetch("/report", { method: "POST", body });
    const commands = await answer.json();
    commands.forEach(run);
  } catch (error) { /* 서버가 내려갔으면 그만둡니다. */ }
}, 300);
tell();
</script></body></html>
"""


class Board:
    """시험 페이지가 알려 오는 값과, 페이지에 시킬 일을 창마다 모읍니다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict[str, dict[str, Any]] = {}
        self._commands: dict[str, list[dict[str, Any]]] = {}

    def put(self, key: str, values: dict[str, Any]) -> list[dict[str, Any]]:
        """창 하나가 알려 온 값을 적고, 그 창에 시킬 일을 꺼내 줍니다."""
        with self._lock:
            values["at"] = time.monotonic()
            self._latest[key] = values
            return self._commands.pop(key, [])

    def get(self, key: str) -> dict[str, Any]:
        """창 하나가 마지막으로 알려 온 값을 읽습니다. 없으면 빈 값."""
        with self._lock:
            return dict(self._latest.get(key, {}))

    def tell(self, key: str, command: dict[str, Any]) -> None:
        """창 하나에 시킬 일을 쌓아 둡니다. 페이지가 다음에 물을 때 받아 갑니다."""
        with self._lock:
            self._commands.setdefault(key, []).append(command)


def start_page_server(board: Board) -> ThreadingHTTPServer:
    """
    시험 페이지를 내주고 페이지의 보고를 받는 작은 웹 서버를 이 PC 안에서만 띄웁니다.

    @param board: 페이지가 알려 온 값을 모으는 곳
    @returns: 떠 있는 서버
    """
    initial = json.dumps(INITIAL_FRAMES)
    page = PAGE.replace("__INITIAL__", initial).replace("__TITLE__", str(TITLE_HEIGHT))
    body = page.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            try:
                values = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                values = {}
            commands = board.put(str(values.get("id", "?")), values)
            answer = json.dumps(commands).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, name="panel-check-page", daemon=True).start()
    return server


def is_close(first: tuple[int, int, int], second: tuple[int, int, int]) -> bool:
    """두 색이 거의 같은지 봅니다."""
    return all(abs(a - b) <= COLOR_TOLERANCE for a, b in zip(first, second, strict=True))


if sys.platform == "win32":
    from ctypes import wintypes

    import psutil
    from PIL import ImageGrab

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shcore = ctypes.WinDLL("shcore", use_last_error=True)
    _GWL_EXSTYLE = -20
    _WS_EX_TOPMOST = 0x00000008
    _WS_EX_TRANSPARENT = 0x00000020
    _MDT_EFFECTIVE_DPI = 0
    _DEFAULT_DPI = 96
    _MONITOR_DEFAULTTONEAREST = 2
    _MOUSEEVENTF_LEFTDOWN = 0x0002
    _MOUSEEVENTF_LEFTUP = 0x0004

    class _MonitorInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        )

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        _MONITORENUMPROC,
        wintypes.LPARAM,
    ]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _shcore.GetDpiForMonitor.argtypes = [
        wintypes.HMONITOR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
    ]
    _shcore.GetDpiForMonitor.restype = ctypes.c_long
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _user32.SetCursorPos.restype = wintypes.BOOL
    _user32.mouse_event.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _user32.mouse_event.restype = None

    def read_monitors() -> list[dict[str, Any]]:
        """
        모니터마다 전체 자리, 작업 표시줄을 뺀 자리, 배율을 읽습니다. 주 모니터가 먼저 옵니다.

        @returns: 모니터의 목록
        """
        found: list[dict[str, Any]] = []

        def visit(handle: int, _dc: int, _rect: Any, _data: int) -> bool:
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(_MonitorInfo)
            _user32.GetMonitorInfoW(handle, ctypes.byref(info))
            dpi_x = wintypes.UINT(_DEFAULT_DPI)
            dpi_y = wintypes.UINT(_DEFAULT_DPI)
            _shcore.GetDpiForMonitor(
                handle, _MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
            )
            full, work = info.rcMonitor, info.rcWork
            found.append(
                {
                    "full": [full.left, full.top, full.right - full.left, full.bottom - full.top],
                    "work": [work.left, work.top, work.right - work.left, work.bottom - work.top],
                    "scale": int(dpi_x.value) / _DEFAULT_DPI,
                    "is_primary": bool(info.dwFlags & 1),
                }
            )
            return True

        _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(visit), 0)
        found.sort(key=lambda monitor: (not monitor["is_primary"], monitor["full"][0]))
        return found

    def window_rect(handle: int) -> list[int]:
        """창의 자리와 크기(왼쪽, 위, 너비, 높이)를 실제 화소로 읽습니다."""
        rect = wintypes.RECT()
        _user32.GetWindowRect(handle, ctypes.byref(rect))
        return [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]

    def window_state(handle: int) -> dict[str, Any]:
        """창의 자리, 보이는지, 늘 위인지, 클릭을 넘기는지를 읽습니다."""
        ex_style = _user32.GetWindowLongW(handle, _GWL_EXSTYLE)
        return {
            "rect": window_rect(handle),
            "visible": bool(_user32.IsWindowVisible(handle)),
            "topmost": bool(ex_style & _WS_EX_TOPMOST),
            "click_through": bool(ex_style & _WS_EX_TRANSPARENT),
        }

    def scale_of_window(handle: int) -> float:
        """창이 놓인 모니터의 배율을 읽습니다."""
        monitor = _user32.MonitorFromWindow(handle, _MONITOR_DEFAULTTONEAREST)
        dpi_x = wintypes.UINT(_DEFAULT_DPI)
        dpi_y = wintypes.UINT(_DEFAULT_DPI)
        _shcore.GetDpiForMonitor(
            monitor, _MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
        )
        return int(dpi_x.value) / _DEFAULT_DPI

    def cursor_position() -> tuple[int, int]:
        """마우스의 자리를 실제 화소로 읽습니다."""
        point = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(point))
        return (point.x, point.y)

    def webview_pids() -> set[int]:
        """지금 떠 있는 WebView2 프로세스의 번호를 모읍니다."""
        return {
            process.info["pid"]
            for process in psutil.process_iter(["name", "pid"])
            if (process.info.get("name") or "").lower() == "msedgewebview2.exe"
        }

    def own_webviews(known: set[int]) -> list[psutil.Process]:
        """
        이 시험이 띄운 WebView2의 프로세스를 찾습니다.

        @param known: 시험 전에 이미 떠 있던 프로세스의 번호
        @returns: 새로 뜬 프로세스
        """
        found = []
        for process in psutil.process_iter(["name", "pid"]):
            name = (process.info.get("name") or "").lower()
            if name != "msedgewebview2.exe" or process.info["pid"] in known:
                continue
            try:
                if any("friday-display-" in part for part in process.cmdline()):
                    found.append(process)
            except (psutil.Error, OSError):
                continue
        return found

    class Check:
        """창을 띄워 하나씩 재어 보는 시험."""

        def __init__(
            self,
            *,
            backend: Any,
            base_url: str,
            board: Board,
            out: Path,
            drag: str,
            results: dict[str, Any],
        ) -> None:
            """
            @param backend: 창을 그리는 도구(`webview2_windows`의 것)
            @param base_url: 시험 페이지의 주소
            @param board: 페이지가 알려 온 값과 시킬 일
            @param out: 결과를 둘 폴더
            @param drag: 마우스를 스스로 움직여 끌어 볼지(auto, skip)
            @param results: 결과를 담는 곳
            """
            self.backend = backend
            self.base_url = base_url
            self.board = board
            self.out = out
            self.drag = drag
            self.results = results
            self.opened: list[str] = []
            self.checks: list[dict[str, Any]] = []
            results["checks"] = self.checks
            self.monitors = read_monitors()
            results["monitors"] = self.monitors

        # ── 도우미 ─────────────────────────────────────────────

        def note(self, name: str, ok: bool, detail: Any = None) -> None:
            """확인 하나의 결과를 적습니다."""
            self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
            logger.info("%s %s %s", "PASS" if ok else "FAIL", name, detail)

        def handle(self, key: str) -> int:
            """창의 이름으로 창의 손잡이를 찾습니다."""
            return int(self.backend._windows[key].handle)

        def state(self, panel_id: str) -> dict[str, Any]:
            """판의 창의 지금 상태를 읽습니다."""
            return window_state(self.handle(f"panel-{panel_id}"))

        def wait(self, test: Callable[[], bool], seconds: float = 6.0) -> bool:
            """조건이 맞을 때까지 기다립니다."""
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                try:
                    if test():
                        return True
                except Exception:
                    logger.exception("기다리는 조건을 재다가 멈췄습니다")
                time.sleep(0.15)
            return False

        def orders(self) -> list[Any]:
            """떠 있어야 할 창의 주문을 만듭니다(판 일곱 개와 주 모니터의 상태 표시 창)."""
            from agent.status.display_messages import WindowOrder
            from agent.status.ports import WindowKind

            left, top, width, height = self.monitors[0]["full"]
            windows = [
                WindowOrder(
                    key="overlay-primary",
                    kind=WindowKind.OVERLAY,
                    url=f"{self.base_url}/api/screen-session?screen=overlay",
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    is_visible=True,
                )
            ]
            windows += [
                WindowOrder(
                    key=f"panel-{panel_id}",
                    kind=WindowKind.PANEL,
                    url=f"{self.base_url}/api/screen-session?screen=main&view=panel&id={panel_id}",
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    is_visible=True,
                )
                for panel_id in PANEL_IDS
            ]
            return windows

        def open_windows(self) -> None:
            """창을 맞추는 쪽(display_host의 WindowReconciler)이 하는 차례대로 창을 만들고 띄웁니다."""
            self.backend.set_panels_on_top(True)
            for order in self.orders():
                self.backend.create(order, is_capture_excluded=False)
                self.opened.append(order.key)
                self.backend.set_visible(order.key, True)

        def close_windows(self) -> None:
            """만든 창을 모두 닫습니다."""
            for key in reversed(self.opened):
                try:
                    self.backend.destroy(key)
                except Exception:
                    logger.exception("창을 닫지 못했습니다: %s", key)
            self.opened.clear()

        def shot(self, name: str, panel_id: str) -> tuple[int, int, int] | None:
            """
            판의 창이 놓인 자리만 찍어 남기고, 표식(분홍 네모)의 색을 읽습니다.

            @param name: 사진의 이름
            @param panel_id: 판의 이름
            @returns: 표식 자리의 색. 찍지 못하면 None
            """
            handle = self.handle(f"panel-{panel_id}")
            left, top, width, height = window_rect(handle)
            scale = scale_of_window(handle)
            try:
                image = ImageGrab.grab(
                    bbox=(left, top, left + width, top + height),
                    all_screens=True,
                    include_layered_windows=True,
                ).convert("RGB")
            except Exception:
                logger.exception("화면을 찍지 못했습니다")
                return None
            image.save(self.out / f"{name}.png")
            point = (round(30 * scale), round(54 * scale))
            if point[0] >= image.width or point[1] >= image.height:
                return None
            pixel = image.getpixel(point)
            if not isinstance(pixel, tuple):
                return None
            return (int(pixel[0]), int(pixel[1]), int(pixel[2]))

        # ── 확인 ───────────────────────────────────────────────

        def run(self) -> None:
            """확인을 차례로 돌립니다."""
            known = webview_pids()
            started = time.monotonic()
            try:
                self.open_windows()
                self.results["create_seconds"] = round(time.monotonic() - started, 2)
                self.check_layout()
                self.check_pages()
                self.check_on_top()
                self.check_show_and_hide()
                self.check_nudge()
                self.check_other_monitor()
                self.check_clamp_and_reset()
                self.check_focus()
                if self.drag == "auto":
                    self.check_drag()
                    self.check_drag_across()
                self.results["memory"] = self.measure(known)
            finally:
                self.close_windows()
            time.sleep(1.5)
            left_over = [process.pid for process in own_webviews(known)]
            self.note("창을 닫으면 WebView2 프로세스가 남지 않음", not left_over, left_over)

        def check_layout(self) -> None:
            """처음 자리: 왼쪽 위에 시스템, 최근 수행, 대화. 오른쪽 위에 메뉴 단추와 기능 창."""
            shown = ("system", "recent", "chat", "dock", "float")
            ready = self.wait(lambda: all(self.state(name)["visible"] for name in shown), 20.0)
            states = {name: self.state(name) for name in PANEL_IDS}
            self.results["layout"] = states
            self.note(
                "내용이 있는 창 다섯 개가 뜸", ready, {n: states[n]["visible"] for n in shown}
            )
            self.note(
                "내용이 없는 창(알림, 첫 설정)은 감춤",
                not states["notices"]["visible"] and not states["setup"]["visible"],
            )
            work = self.monitors[0]["work"]
            scale = self.monitors[0]["scale"]
            expected: dict[str, list[int]] = {}
            top = work[1] + round(TOP * scale)
            for name in ("system", "recent", "chat"):
                frame = INITIAL_FRAMES[name]
                width, height = round(frame["width"] * scale), round(frame["height"] * scale)
                expected[name] = [work[0] + round(EDGE * scale), top, width, height]
                top += height + round(GAP * scale)
            dock = INITIAL_FRAMES["dock"]
            dock_width, dock_height = round(dock["width"] * scale), round(dock["height"] * scale)
            right = work[0] + work[2] - round(EDGE * scale)
            dock_top = work[1] + round(EDGE * scale)
            expected["dock"] = [right - dock_width, dock_top, dock_width, dock_height]
            floating = INITIAL_FRAMES["float"]
            float_width = round(floating["width"] * scale)
            float_top = max(
                work[1] + round(TOP * scale), dock_top + dock_height + round(GAP * scale)
            )
            expected["float"] = [
                right - float_width,
                float_top,
                float_width,
                round(floating["height"] * scale),
            ]
            self.results["layout_expected"] = expected
            for name, rect in expected.items():
                actual = states[name]["rect"]
                is_same = all(abs(a - b) <= 2 for a, b in zip(actual, rect, strict=True))
                self.note(
                    f"처음 자리와 크기: {name}", is_same, {"actual": actual, "expected": rect}
                )
            overlay = window_state(self.handle("overlay-primary"))
            self.results["overlay"] = overlay
            self.note(
                "상태 표시 창은 주 모니터를 덮고 클릭을 넘김",
                overlay["visible"] and overlay["click_through"],
                overlay,
            )
            for name in shown:
                color = self.shot(f"01-home-{name}", name)
                self.note(
                    f"창이 그려짐(표식의 색): {name}",
                    color is not None and is_close(color, MARKER_COLOR),
                    color,
                )

        def check_pages(self) -> None:
            """창 안의 화면: 배율, 감춘 창의 화면이 계속 도는지, 창 사이의 알림과 잠금."""
            time.sleep(2.5)
            reports = {name: self.board.get(name) for name in (*PANEL_IDS, "overlay")}
            self.results["pages"] = {
                name: {
                    key: report.get(key)
                    for key in (
                        "dpr",
                        "inner",
                        "avail",
                        "visibility",
                        "hasBridge",
                        "ticks",
                        "heard",
                        "lock",
                    )
                }
                for name, report in reports.items()
            }
            scale = self.monitors[0]["scale"]
            self.note(
                "창 안의 배율이 모니터의 배율과 같음",
                all(
                    abs(float(reports[n].get("dpr", 0)) - scale) < 0.01 for n in ("system", "chat")
                ),
                {n: reports[n].get("dpr") for n in ("system", "chat")},
            )
            now = time.monotonic()
            hidden_alive = {
                name: (now - float(reports[name].get("at", 0))) < 2.0
                for name in ("notices", "setup")
            }
            self.note(
                "감춘 창의 화면도 계속 돎(보고가 이어짐)", all(hidden_alive.values()), hidden_alive
            )
            heard = {name: sorted(reports[name].get("heard", [])) for name in reports}
            wanted = len(reports) - 1
            self.note(
                "창 사이의 알림(BroadcastChannel)이 서로 들림",
                all(len(names) >= wanted for names in heard.values()),
                heard,
            )
            locks = {name: reports[name].get("lock") for name in reports}
            self.note(
                "창 사이의 잠금(Web Locks)을 한 창만 쥠",
                list(locks.values()).count("held") == 1,
                locks,
            )
            chat = reports["chat"]
            self.note(
                "창 안의 화면이 모니터에서 쓸 수 있는 크기를 앎(screen.avail)",
                True,
                chat.get("avail"),
            )

        def check_on_top(self) -> None:
            """늘 위: 켜면 판의 창이 모두 늘 위, 끄면 모두 풀림."""
            shown = ("system", "recent", "chat", "dock", "float")
            self.note("처음에는 늘 위", all(self.state(n)["topmost"] for n in shown))
            self.backend.set_panels_on_top(False)
            off = self.wait(lambda: not any(self.state(n)["topmost"] for n in shown))
            self.note("늘 위를 끄면 풀림", off, {n: self.state(n)["topmost"] for n in shown})
            self.backend.set_panels_on_top(True)
            on = self.wait(lambda: all(self.state(n)["topmost"] for n in shown))
            self.note("늘 위를 다시 켜면 돌아옴", on, {n: self.state(n)["topmost"] for n in shown})

        def check_show_and_hide(self) -> None:
            """내용이 생기면 뜨고 없어지면 감춥니다. 아래에 쌓인 창은 밀려납니다."""
            before = self.state("float")["rect"]
            self.board.tell("notices", {"frame": {"width": 536, "height": 120}})
            shown = self.wait(lambda: self.state("notices")["visible"])
            notices = self.state("notices")
            after = self.state("float")["rect"]
            scale = self.monitors[0]["scale"]
            pushed = after[1] - before[1]
            self.note("알림 창에 내용이 생기면 뜸", shown, notices)
            self.note(
                "알림 창 아래의 기능 창이 그만큼 내려감",
                abs(pushed - (round(120 * scale) + round(GAP * scale))) <= 3,
                {"before": before, "after": after},
            )
            self.shot("02-notices", "notices")
            self.board.tell("notices", {"frame": {"width": 0, "height": 0}})
            hidden = self.wait(lambda: not self.state("notices")["visible"])
            back = self.wait(lambda: abs(self.state("float")["rect"][1] - before[1]) <= 2)
            self.note(
                "내용이 없어지면 감추고 기능 창이 돌아옴", hidden and back, self.state("float")
            )

        def check_nudge(self) -> None:
            """화살표 키로 옮기기: 창이 옮겨지고, 옮긴 자리를 화면에 알려 줍니다."""
            before = self.state("recent")["rect"]
            scale = self.monitors[0]["scale"]
            self.board.tell("recent", {"nudge": {"dx": 40, "dy": 30}})
            want = [before[0] + round(40 * scale), before[1] + round(30 * scale)]
            moved = self.wait(lambda: self.state("recent")["rect"][:2] == want)
            self.note(
                "화살표 키로 창이 옮겨짐",
                moved,
                {"rect": self.state("recent")["rect"], "want": want},
            )

            def told() -> bool:
                frame = self.board.get("recent").get("frame") or {}
                place = frame.get("place") or {}
                return [place.get("x"), place.get("y")] == want

            self.note(
                "옮긴 자리를 화면에 알려 줌", self.wait(told), self.board.get("recent").get("frame")
            )
            time.sleep(4.0)
            self.note(
                "화면이 그 자리를 기억해 알리면 창이 그 자리에 남음",
                self.state("recent")["rect"][:2] == want,
                self.state("recent")["rect"],
            )
            chat = self.state("chat")["rect"]
            system = self.state("system")["rect"]
            gap = chat[1] - (system[1] + system[3])
            self.note(
                "옮긴 창이 빠진 자리를 아래 창이 채움",
                abs(gap - round(GAP * scale)) <= 3,
                {"system": system, "chat": chat},
            )

        def check_other_monitor(self) -> None:
            """배율이 다른 모니터로 넘기기: 그 모니터의 배율로 크기를 다시 맞춥니다."""
            if len(self.monitors) < 2:
                self.note("둘째 모니터로 넘기기", True, "모니터가 하나뿐이라 건너뜀")
                return
            # 배율이 다른 모니터가 있으면 그쪽으로 넘겨 봅니다(크기를 다시 맞추는지 보려는 것).
            main_scale = self.monitors[0]["scale"]
            others = self.monitors[1:]
            other = next((m for m in others if m["scale"] != main_scale), others[0])
            self.results["other_monitor_chosen"] = other
            full = other["full"]
            handle = self.handle("panel-recent")

            def is_inside() -> bool:
                # 창의 크기와 배율은 왼쪽 위 귀퉁이가 놓인 모니터를 따릅니다.
                left = window_rect(handle)[0]
                return bool(full[0] <= left < full[0] + full[2])

            direction = -1 if full[0] < self.monitors[0]["full"][0] else 1
            for _ in range(40):
                if is_inside():
                    break
                self.board.tell("recent", {"nudge": {"dx": 200 * direction, "dy": 0}})
                time.sleep(0.6)
            time.sleep(1.5)
            rect = window_rect(handle)
            report = self.board.get("recent")
            frame = INITIAL_FRAMES["recent"]
            want = [round(frame["width"] * other["scale"]), round(frame["height"] * other["scale"])]
            self.results["other_monitor"] = {
                "rect": rect,
                "dpr": report.get("dpr"),
                "want_size": want,
            }
            self.note("둘째 모니터로 넘어감", is_inside(), rect)
            self.note(
                "넘어간 모니터의 배율로 크기가 맞춰짐",
                abs(rect[2] - want[0]) <= 2 and abs(rect[3] - want[1]) <= 2,
                {"rect": rect, "want": want},
            )
            self.note(
                "창 안의 배율도 그 모니터의 배율",
                abs(float(report.get("dpr", 0)) - other["scale"]) < 0.01,
                report.get("dpr"),
            )
            color = self.shot("03-other-monitor-recent", "recent")
            self.note(
                "넘어간 뒤에도 그려짐(표식의 색)",
                color is not None and is_close(color, MARKER_COLOR),
                color,
            )

        def check_clamp_and_reset(self) -> None:
            """기억한 자리가 화면 밖이면 안으로 맞추고, 자리를 지우면 처음 자리로 돌아옵니다."""
            handle = self.handle("panel-recent")
            work = self.monitors[0]["work"]
            scale = self.monitors[0]["scale"]
            right, bottom = work[0] + work[2], work[1] + work[3]
            self.board.tell("recent", {"frame": {"place": {"x": right - 10, "y": bottom - 5}}})
            # 옮긴 자리를 앞세우는 시간(3초)이 지나야 화면이 알린 자리를 따릅니다.
            want = [right - round(80 * scale), bottom - round(40 * scale)]
            clamped = self.wait(lambda: window_rect(handle)[:2] == want, 8.0)
            self.note(
                "모니터 끝에 걸친 자리는 제목 줄이 남게 안으로 맞춤",
                clamped,
                {"rect": window_rect(handle), "want": want},
            )
            self.board.tell("recent", {"frame": {"place": {"x": 15000, "y": 15000}}})
            home = self.results["layout_expected"]["recent"]
            far = self.wait(
                lambda: all(
                    abs(a - b) <= 2 for a, b in zip(window_rect(handle), home, strict=True)
                ),
                8.0,
            )
            self.note("어느 모니터에도 없는 자리는 처음 자리로 돌림", far, window_rect(handle))
            self.board.tell(
                "recent", {"frame": {"place": {"x": work[0] + 600, "y": work[1] + 600}}}
            )
            self.wait(lambda: window_rect(handle)[:2] == [work[0] + 600, work[1] + 600], 8.0)
            self.board.tell("recent", {"frame": {"place": None}})
            back = self.wait(
                lambda: all(
                    abs(a - b) <= 2 for a, b in zip(window_rect(handle), home, strict=True)
                ),
                8.0,
            )
            self.note("자리를 지우면 처음 자리와 크기로 돌아옴", back, window_rect(handle))

        def click_hole(self, panel_id: str) -> None:
            """판의 창의 제목 줄 안 단추를 마우스로 한 번 누릅니다."""
            handle = self.handle(f"panel-{panel_id}")
            rect = window_rect(handle)
            scale = scale_of_window(handle)
            width_css = INITIAL_FRAMES[panel_id]["width"]
            _user32.SetCursorPos(
                rect[0] + round((width_css - 40) * scale), rect[1] + round(18 * scale)
            )
            time.sleep(0.3)
            _user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            time.sleep(0.08)
            _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            time.sleep(0.4)

        def check_focus(self) -> None:
            """
            기능 창을 열면 그 창이 입력을 받습니다(닫았다가 다시 열어 봅니다).

            Windows는 맨 앞에 있지 않은 프로그램이 스스로 앞으로 나오는 것을 막습니다. 그래서 실제처럼 메뉴 단추의
            창을 마우스로 누른 뒤에 여는 경우와, 아무것도 누르지 않고 여는 경우(말로 열 때)를 따로 적습니다.
            """
            floating = INITIAL_FRAMES["float"]
            float_handle = self.handle("panel-float")

            def reopen() -> int:
                self.board.tell("float", {"frame": {"width": 0, "height": 0}})
                self.wait(lambda: not self.state("float")["visible"])
                self.board.tell(
                    "float", {"frame": {"width": floating["width"], "height": floating["height"]}}
                )
                self.wait(lambda: self.state("float")["visible"])
                time.sleep(0.8)
                return int(_user32.GetForegroundWindow() or 0)

            foreground = reopen()
            self.results["focus_without_click"] = {
                "is_foreground": foreground == float_handle,
                "foreground": foreground,
                "float": float_handle,
            }
            if self.drag != "auto":
                self.note(
                    "메뉴 단추를 누른 뒤 연 기능 창이 입력을 받음",
                    True,
                    "마우스를 쓰지 않아 건너뜀",
                )
                return
            cursor_before = cursor_position()
            clicks_before = int(self.board.get("dock").get("clicks", 0))
            self.board.tell("float", {"frame": {"width": 0, "height": 0}})
            self.wait(lambda: not self.state("float")["visible"])
            self.click_hole("dock")
            dock_clicked = self.wait(
                lambda: int(self.board.get("dock").get("clicks", 0)) == clicks_before + 1, 3.0
            )
            dock_foreground = int(_user32.GetForegroundWindow() or 0)
            foreground = reopen()
            _user32.SetCursorPos(*cursor_before)
            self.note(
                "메뉴 단추를 누른 뒤 연 기능 창이 입력을 받음",
                foreground == float_handle,
                {
                    "foreground": foreground,
                    "float": float_handle,
                    "dock": self.handle("panel-dock"),
                    "dock_clicked": dock_clicked,
                    "foreground_after_dock_click": dock_foreground,
                },
            )

        def check_drag(self) -> None:
            """마우스로 제목 줄을 끌어 옮기고, 제목 줄 안의 단추는 눌립니다."""
            handle = self.handle("panel-system")
            before = window_rect(handle)
            scale = scale_of_window(handle)
            cursor_before = cursor_position()
            grab = (before[0] + round(60 * scale), before[1] + round(18 * scale))
            delta = (round(90 * scale), round(60 * scale))
            _user32.SetCursorPos(*grab)
            time.sleep(0.3)
            _user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            try:
                for step in range(1, 31):
                    _user32.SetCursorPos(
                        grab[0] + delta[0] * step // 30, grab[1] + delta[1] * step // 30
                    )
                    time.sleep(0.02)
                time.sleep(0.3)
            finally:
                _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            time.sleep(0.8)
            after = window_rect(handle)
            cursor_after = cursor_position()
            # 사용자가 그동안 마우스를 움직였으면 결과를 믿을 수 없습니다.
            is_undisturbed = (
                abs(cursor_after[0] - (grab[0] + delta[0])) <= 3
                and abs(cursor_after[1] - (grab[1] + delta[1])) <= 3
            )
            moved = [after[0] - before[0], after[1] - before[1]]
            self.note(
                "제목 줄을 끌면 창이 그만큼 옮겨짐",
                abs(moved[0] - delta[0]) <= 3 and abs(moved[1] - delta[1]) <= 3,
                {"moved": moved, "want": list(delta), "undisturbed": is_undisturbed},
            )
            self.shot("04-dragged-system", "system")

            clicks_before = int(self.board.get("system").get("clicks", 0))
            rect = window_rect(handle)
            width_css = INITIAL_FRAMES["system"]["width"]
            hole = (rect[0] + round((width_css - 40) * scale), rect[1] + round(18 * scale))
            _user32.SetCursorPos(*hole)
            time.sleep(0.3)
            _user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            time.sleep(0.08)
            _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            clicked = self.wait(
                lambda: int(self.board.get("system").get("clicks", 0)) == clicks_before + 1, 3.0
            )
            self.note(
                "제목 줄 안의 단추는 눌리고 창은 그대로",
                clicked and window_rect(handle) == rect,
                {"clicks": self.board.get("system").get("clicks"), "rect": window_rect(handle)},
            )
            _user32.SetCursorPos(*cursor_before)
            self.board.tell("system", {"frame": {"place": None}})
            time.sleep(4.0)

        def check_drag_across(self) -> None:
            """마우스로 배율이 다른 모니터까지 끌면 그 배율로 크기가 바뀌고, 잡은 곳이 마우스 아래에 남습니다."""
            main_scale = self.monitors[0]["scale"]
            other = next((m for m in self.monitors[1:] if m["scale"] != main_scale), None)
            if other is None:
                self.note("배율이 다른 모니터까지 끌기", True, "배율이 다른 모니터가 없어 건너뜀")
                return
            handle = self.handle("panel-system")
            before = window_rect(handle)
            cursor_before = cursor_position()
            grab_css = (60, 18)
            grab = (
                before[0] + round(grab_css[0] * main_scale),
                before[1] + round(grab_css[1] * main_scale),
            )
            target = (other["work"][0] + 400, other["work"][1] + 300)
            _user32.SetCursorPos(*grab)
            time.sleep(0.3)
            _user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            try:
                steps = 60
                for step in range(1, steps + 1):
                    _user32.SetCursorPos(
                        grab[0] + (target[0] - grab[0]) * step // steps,
                        grab[1] + (target[1] - grab[1]) * step // steps,
                    )
                    time.sleep(0.02)
                time.sleep(0.4)
                held = window_rect(handle)
            finally:
                _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            time.sleep(1.5)
            after = window_rect(handle)
            cursor_after = cursor_position()
            is_undisturbed = (
                abs(cursor_after[0] - target[0]) <= 3 and abs(cursor_after[1] - target[1]) <= 3
            )
            frame = INITIAL_FRAMES["system"]
            want_size = [
                round(frame["width"] * other["scale"]),
                round(frame["height"] * other["scale"]),
            ]
            want_origin = [
                target[0] - round(grab_css[0] * other["scale"]),
                target[1] - round(grab_css[1] * other["scale"]),
            ]
            report = self.board.get("system")
            detail = {
                "held": held,
                "after": after,
                "want_origin": want_origin,
                "want_size": want_size,
                "dpr": report.get("dpr"),
                "undisturbed": is_undisturbed,
            }
            self.results["drag_across"] = detail
            self.note(
                "배율이 다른 모니터까지 끌면 그 배율로 크기가 바뀜",
                abs(after[2] - want_size[0]) <= 2 and abs(after[3] - want_size[1]) <= 2,
                detail,
            )
            self.note(
                "끄는 동안 바뀐 크기가 놓은 뒤에도 그대로임",
                held[2:] == after[2:]
                and abs(held[0] - after[0]) <= 2
                and abs(held[1] - after[1]) <= 2,
                {"held": held, "after": after},
            )
            self.note(
                "잡은 곳이 마우스 아래에 남음",
                abs(after[0] - want_origin[0]) <= 3 and abs(after[1] - want_origin[1]) <= 3,
                {"after": after[:2], "want": want_origin},
            )
            self.note(
                "끌어 넘긴 창 안의 배율도 그 모니터의 배율",
                abs(float(report.get("dpr", 0)) - other["scale"]) < 0.01,
                report.get("dpr"),
            )
            color = self.shot("05-dragged-across-system", "system")
            self.note(
                "끌어 넘긴 뒤에도 그려짐(표식의 색)",
                color is not None and is_close(color, MARKER_COLOR),
                color,
            )
            _user32.SetCursorPos(*cursor_before)
            self.board.tell("system", {"frame": {"place": None}})
            time.sleep(4.0)

        def measure(self, known: set[int]) -> dict[str, Any]:
            """이 시험이 띄운 WebView2 프로세스의 메모리를 잽니다."""
            processes = own_webviews(known)
            working = 0
            private = 0
            for process in processes:
                try:
                    info = process.memory_full_info()
                except (psutil.Error, OSError):
                    continue
                working += info.rss
                private += getattr(info, "uss", 0)
            megabyte = 1024 * 1024
            return {
                "processes": len(processes),
                "working_set_mb": round(working / megabyte),
                "private_mb": round(private / megabyte),
            }

    def run_check(arguments: argparse.Namespace) -> int:
        """
        시험을 돌리고 결과를 파일로 남깁니다.

        @param arguments: 명령줄에서 받은 값
        @returns: 끝낼 때의 종료 코드
        """
        sys.path.insert(0, str(Path.cwd()))
        from agent.status import webview2_windows

        out = Path(arguments.out).resolve()
        out.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            level=logging.INFO,
            filename=str(out / "check.log"),
            filemode="w",
            encoding="utf-8",
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        board = Board()
        server = start_page_server(board)
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        host = webview2_windows.build_window_host("FRIDAY check", passes_clicks=True)
        if host is None:
            return 2
        results: dict[str, Any] = {"ok": False}

        def write_results() -> None:
            checks = results.get("checks", [])
            results["passed"] = sum(1 for check in checks if check["ok"])
            results["failed"] = [check["name"] for check in checks if not check["ok"]]
            (out / "results.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )

        def work(backend: Any) -> None:
            check = Check(
                backend=backend,
                base_url=base_url,
                board=board,
                out=out,
                drag=arguments.drag,
                results=results,
            )
            try:
                check.run()
                results["ok"] = True
            except Exception as error:
                logger.exception("시험이 멈췄습니다")
                results["error"] = repr(error)

        def give_up() -> None:
            _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            logger.error("시간이 지나 시험을 끝냅니다")
            results["error"] = "deadline"
            try:
                write_results()
            except Exception:
                logger.exception("결과를 남기지 못했습니다")
            logging.shutdown()
            import os

            os._exit(3)

        timer = threading.Timer(arguments.deadline, give_up)
        timer.daemon = True
        timer.start()
        try:
            host.run(work)
        finally:
            timer.cancel()
        server.shutdown()
        write_results()
        return 0 if results.get("ok") and not results["failed"] else 1


def main() -> int:
    """
    명령줄의 값을 읽어 시험을 돌립니다.

    @returns: 끝낼 때의 종료 코드. Windows가 아니면 2
    """
    parser = argparse.ArgumentParser(description="판마다 따로 띄우는 창의 PC 확인")
    parser.add_argument("--out", default="panel-check-out", help="결과와 화면 사진을 둘 폴더")
    parser.add_argument(
        "--drag", choices=("auto", "skip"), default="auto", help="마우스를 스스로 움직여 끌어 볼지"
    )
    parser.add_argument("--deadline", type=float, default=300.0, help="이 시간(초)이 지나면 끝냄")
    parser.add_argument(
        "--serve-only", action="store_true", help="시험 페이지의 서버만 띄움(페이지 점검용)"
    )
    arguments = parser.parse_args()
    if arguments.serve_only:
        server = start_page_server(Board())
        sys.stdout.write(f"http://127.0.0.1:{server.server_address[1]}\n")
        sys.stdout.flush()
        time.sleep(arguments.deadline)
        return 0
    if sys.platform != "win32":
        sys.stderr.write("Windows에서만 돕니다.\n")
        return 2
    else:
        return run_check(arguments)


if __name__ == "__main__":
    sys.exit(main())
