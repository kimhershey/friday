/**
 * @file hostWindow.ts
 * @description 판마다 따로 띄운 창 안의 화면이, 창을 띄운 쪽(호스트 에이전트)에 크기와 자리를 알리고 옮긴 자리를 듣습니다(UX-01~03).
 * @module common/lib/hostWindow
 *
 * 창을 띄운 쪽은 `window.pywebview.api`에 알리는 함수를 내놓고(agent/status/webview2_windows.py의 BRIDGE_SCRIPT),
 * 창을 옮긴 자리는 `fridayhost` 사건으로 알려 줍니다. 브라우저로 연 화면에는 알릴 곳이 없습니다.
 * 길이는 화면의 길이 단위(CSS 화소)로 알리고, 창을 띄운 쪽이 모니터의 배율을 곱합니다. 기억해 둔 자리만
 * 모든 모니터를 잇는 좌표(실제 화소)입니다.
 */

/** 창을 띄운 쪽이 화면에 알릴 때 쓰는 사건의 이름. */
export const HOST_EVENT = "fridayhost";

/** 창을 옮겼다고 알리는 글의 종류. 호스트 에이전트(webview2_windows.py)와 같습니다. */
const MOVED_KIND = "window_moved";

/** 끌 수 있는 자리의 표시. 제목 줄에 붙입니다. */
export const DRAG_ATTRIBUTE = "data-window-drag";

const DRAG_SELECTOR = `[${DRAG_ATTRIBUTE}]`;

/** 끌 수 있는 자리 안에서 끌기로 보지 않는 요소. 단추와 링크는 그대로 눌립니다. */
const HOLE_SELECTOR = "a, button:not([data-drag-handle]), input, textarea, select";

/** 제목 줄이 얇아도 잡기 쉽게, 끌 수 있는 자리를 위와 옆으로 넓히는 길이(CSS 화소). 판의 안쪽 여백만큼입니다. */
const DRAG_MARGIN = 10;

/** 끌 수 있는 자리를 아래로 넓히는 길이(CSS 화소). 제목 줄 아래의 내용을 덮지 않게 조금만 넓힙니다. */
const DRAG_MARGIN_BELOW = 4;

/** 한 번에 알리는 자리의 수. 호스트 에이전트가 받는 수(panel_layout.MAX_DRAG_RECTS)보다 적어야 합니다. */
export const MAX_DRAG_RECTS = 30;

/** 창의 처음 자리. 호스트 에이전트의 `PanelHome`과 같은 모양입니다. */
export type HostHome = {
  /** 가로 자리를 모니터의 어느 쪽에서 재는지. 가운데면 모니터의 한가운데에 둡니다. */
  align: "left" | "right" | "center";
  /** 그 쪽 끝에서 떨어진 거리 */
  x: number;
  /** 모니터의 위에서 떨어진 거리 */
  y: number;
  /** 쌓음의 이름. 같은 이름의 창은 위에서 아래로 차례로 놓입니다. 없으면 null */
  stack: string | null;
  /** 쌓음 안에서의 차례. 작을수록 위입니다. */
  order: number;
};

/** 기억해 둔 자리(실제 화소, 모든 모니터를 잇는 좌표). */
export type HostPlace = {
  x: number;
  y: number;
};

/** 창을 띄운 쪽에 알리는 창의 크기와 자리. */
export type HostFrame = {
  /** 자리를 기억하는 이름 */
  name: string;
  /** 내용의 너비. 0이면 창을 띄우지 않습니다. */
  width: number;
  /** 내용의 높이. 0이면 창을 띄우지 않습니다. */
  height: number;
  home: HostHome;
  /** 기억해 둔 자리. 옮긴 적이 없으면 null */
  place: HostPlace | null;
  /** 뜰 때 포커스를 받을지 */
  focus: boolean;
};

/** 자리 하나: 왼쪽, 위, 너비, 높이(CSS 화소). */
export type DragRect = readonly [left: number, top: number, width: number, height: number];

/** 끌 수 있는 자리와 그 안의 구멍(단추). */
export type DragRegions = {
  handles: DragRect[];
  holes: DragRect[];
};

/** 창을 띄운 쪽에 알리는 함수들. */
export type HostWindow = {
  setFrame: (frame: HostFrame) => void;
  setDragRegions: (regions: DragRegions) => void;
  /** 창을 조금 옮겨 달라고 합니다(화살표 키). 거리는 CSS 화소입니다. */
  nudge: (dx: number, dy: number) => void;
};

/** 창을 옮긴 자리의 알림. */
export type WindowMoved = {
  name: string;
  place: HostPlace;
};

type Box = { left: number; top: number; width: number; height: number };

/** 자리를 잴 수 있는 요소. 문서의 요소가 이 모양입니다. */
export type DragElement = {
  getBoundingClientRect: () => Box;
  querySelectorAll: (selector: string) => Iterable<DragElement>;
};

/** 요소를 찾을 수 있는 뿌리. 문서가 이 모양입니다. */
export type DragRoot = {
  querySelectorAll: (selector: string) => Iterable<DragElement>;
};

/**
 * 창을 띄운 쪽이 내놓은 함수들을 찾습니다. 브라우저로 연 화면에는 없습니다.
 * @param {unknown} host - 화면의 window
 * @returns {HostWindow | null} 알리는 함수들. 없으면 null
 */
export function readHostWindow(host: unknown): HostWindow | null {
  if (typeof host !== "object" || host === null) {
    return null;
  }
  const bridge = (host as { pywebview?: unknown }).pywebview;
  if (typeof bridge !== "object" || bridge === null) {
    return null;
  }
  const api = (bridge as { api?: unknown }).api;
  if (typeof api !== "object" || api === null) {
    return null;
  }
  const functions = api as Record<string, unknown>;
  const setFrame = functions.set_window_frame;
  const setDragRegions = functions.set_drag_regions;
  const nudge = functions.nudge_window;
  const hasAll =
    typeof setFrame === "function" &&
    typeof setDragRegions === "function" &&
    typeof nudge === "function";
  if (!hasAll) {
    return null;
  }
  return {
    setFrame: (frame) => void setFrame.call(api, frame),
    setDragRegions: (regions) => void setDragRegions.call(api, regions),
    nudge: (dx, dy) => void nudge.call(api, { dx, dy }),
  };
}

/**
 * 창을 띄운 쪽이 알린 것에서 창을 옮긴 자리를 읽습니다.
 * @param {unknown} detail - `fridayhost` 사건의 내용
 * @returns {WindowMoved | null} 옮긴 창의 이름과 자리. 다른 알림이거나 모양이 다르면 null
 */
export function parseWindowMoved(detail: unknown): WindowMoved | null {
  if (typeof detail !== "object" || detail === null) {
    return null;
  }
  const message = detail as Record<string, unknown>;
  const { name, x, y } = message;
  const isMoved = message.kind === MOVED_KIND && typeof name === "string";
  if (!isMoved || !Number.isInteger(x) || !Number.isInteger(y)) {
    return null;
  }
  return { name, place: { x: x as number, y: y as number } };
}

/**
 * 잰 자리를 정수의 사각형으로 맞춥니다.
 * @param {Box} box - 요소의 자리
 * @param {number} margin - 위와 옆으로 넓힐 길이
 * @param {number} marginBelow - 아래로 넓힐 길이
 * @returns {DragRect | null} 사각형. 넓이가 없으면 null
 */
function toRect(box: Box, margin: number, marginBelow: number): DragRect | null {
  if (box.width <= 0 || box.height <= 0) {
    return null;
  }
  const left = Math.floor(box.left - margin);
  const top = Math.floor(box.top - margin);
  const right = Math.ceil(box.left + box.width + margin);
  const bottom = Math.ceil(box.top + box.height + marginBelow);
  return [left, top, right - left, bottom - top];
}

/**
 * 화면에서 끌 수 있는 자리(제목 줄)와 그 안의 단추를 잽니다.
 * @param {DragRoot} root - 찾을 뿌리(문서)
 * @returns {DragRegions} 끌 수 있는 자리와 구멍. 많으면 앞의 것만 남깁니다.
 */
export function measureDragRegions(root: DragRoot): DragRegions {
  const handles: DragRect[] = [];
  const holes: DragRect[] = [];
  for (const element of root.querySelectorAll(DRAG_SELECTOR)) {
    // 1) 제목 줄은 둘레로 조금 넓혀 잡기 쉽게 합니다.
    const handle = toRect(element.getBoundingClientRect(), DRAG_MARGIN, DRAG_MARGIN_BELOW);
    if (handle === null || handles.length >= MAX_DRAG_RECTS) {
      continue;
    }
    handles.push(handle);

    // 2) 그 안의 단추와 입력 칸은 끌기로 보지 않습니다.
    for (const control of element.querySelectorAll(HOLE_SELECTOR)) {
      const hole = toRect(control.getBoundingClientRect(), 0, 0);
      if (hole !== null && holes.length < MAX_DRAG_RECTS) {
        holes.push(hole);
      }
    }
  }
  return { handles, holes };
}

/**
 * 알릴 내용을 견줄 수 있는 글로 바꿉니다. 앞서 알린 것과 같으면 다시 알리지 않는 데 씁니다.
 * @param {HostFrame} frame - 창의 크기와 자리
 * @param {DragRegions} regions - 끌 수 있는 자리
 * @returns {string} 내용이 같으면 같은 글
 */
export function hostReportKey(frame: HostFrame, regions: DragRegions): string {
  return JSON.stringify([frame, regions]);
}
