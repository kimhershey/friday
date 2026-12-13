/**
 * @file hostWindow.test.ts
 * @description 따로 띄운 창 안의 화면이 창을 띄운 쪽과 주고받는 것의 읽기와 재기를 확인합니다.
 * @module common/lib/hostWindow.test
 */

import { describe, expect, it } from "vitest";

import {
  MAX_DRAG_RECTS,
  hostReportKey,
  measureDragRegions,
  parseWindowMoved,
  readHostWindow,
  type DragElement,
  type HostFrame,
} from "@/common/lib/hostWindow";

/**
 * 자리를 정해 둔 가짜 요소를 만듭니다.
 * @param {[number, number, number, number]} box - 왼쪽, 위, 너비, 높이
 * @param {DragElement[]} [controls] - 그 안의 단추
 * @returns {DragElement} 가짜 요소
 */
function element(
  box: [number, number, number, number],
  controls: DragElement[] = [],
): DragElement {
  const [left, top, width, height] = box;
  return {
    getBoundingClientRect: () => ({ left, top, width, height }),
    querySelectorAll: () => controls,
  };
}

const FRAME: HostFrame = {
  name: "chat",
  width: 380,
  height: 420,
  home: { align: "left", x: 24, y: 84, stack: "left", order: 2 },
  place: null,
  focus: false,
};

describe("readHostWindow", () => {
  it("창을 띄운 쪽이 내놓은 함수로 알린다", () => {
    const calls: unknown[] = [];
    const api = {
      set_window_frame: (payload: unknown) => calls.push(["frame", payload]),
      set_drag_regions: (payload: unknown) => calls.push(["drag", payload]),
      nudge_window: (payload: unknown) => calls.push(["nudge", payload]),
    };

    const host = readHostWindow({ pywebview: { api } });
    host?.setFrame(FRAME);
    host?.setDragRegions({ handles: [[0, 0, 380, 40]], holes: [] });
    host?.nudge(16, 0);

    expect(calls).toEqual([
      ["frame", FRAME],
      ["drag", { handles: [[0, 0, 380, 40]], holes: [] }],
      ["nudge", { dx: 16, dy: 0 }],
    ]);
  });

  it("브라우저로 연 화면이나 함수가 모자란 창에서는 없다", () => {
    expect(readHostWindow({})).toBeNull();
    expect(readHostWindow(null)).toBeNull();
    expect(readHostWindow({ pywebview: { api: { set_solid_regions: () => true } } })).toBeNull();
  });
});

describe("parseWindowMoved", () => {
  it("옮긴 창의 이름과 자리를 읽는다", () => {
    expect(parseWindowMoved({ kind: "window_moved", name: "chat", x: -900, y: 40 })).toEqual({
      name: "chat",
      place: { x: -900, y: 40 },
    });
  });

  it("다른 알림이거나 모양이 다르면 읽지 않는다", () => {
    expect(parseWindowMoved({ kind: "window_closed", name: "chat", x: 1, y: 2 })).toBeNull();
    expect(parseWindowMoved({ kind: "window_moved", name: "chat", x: 1.5, y: 2 })).toBeNull();
    expect(parseWindowMoved({ kind: "window_moved", name: 3, x: 1, y: 2 })).toBeNull();
    expect(parseWindowMoved("window_moved")).toBeNull();
  });
});

describe("measureDragRegions", () => {
  it("제목 줄은 둘레로 넓히고, 그 안의 단추는 구멍으로 잰다", () => {
    const button = element([330.2, 14.5, 40, 24]);
    const root = { querySelectorAll: () => [element([14, 12, 352, 18], [button])] };

    expect(measureDragRegions(root)).toEqual({
      handles: [[4, 2, 372, 32]],
      holes: [[330, 14, 41, 25]],
    });
  });

  it("그려지지 않은 자리는 빼고, 너무 많으면 앞의 것만 남긴다", () => {
    const hidden = element([0, 0, 0, 0]);
    const many = Array.from({ length: MAX_DRAG_RECTS + 5 }, () => element([0, 0, 10, 10]));
    const root = { querySelectorAll: () => [hidden, ...many] };

    expect(measureDragRegions(root).handles).toHaveLength(MAX_DRAG_RECTS);
  });
});

describe("hostReportKey", () => {
  it("내용이 같으면 같고, 크기나 자리가 바뀌면 다르다", () => {
    const regions = { handles: [], holes: [] };
    const same = hostReportKey(FRAME, regions);

    expect(hostReportKey({ ...FRAME }, { handles: [], holes: [] })).toBe(same);
    expect(hostReportKey({ ...FRAME, height: 421 }, regions)).not.toBe(same);
    expect(hostReportKey({ ...FRAME, place: { x: 1, y: 2 } }, regions)).not.toBe(same);
    expect(hostReportKey(FRAME, { handles: [[0, 0, 1, 1]], holes: [] })).not.toBe(same);
  });
});
