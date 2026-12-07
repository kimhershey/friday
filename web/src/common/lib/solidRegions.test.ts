/**
 * @file solidRegions.test.ts
 * @description 입력을 받는 자리를 재고 다듬는 함수와, 창을 띄운 쪽의 알리는 함수를 찾는 함수를 확인합니다(UI-15).
 * @module common/lib/solidRegions.test
 */

import { describe, expect, it, vi } from "vitest";

import {
  MAX_SOLID_RECTS,
  measureSolidRects,
  readSolidRegionSink,
  solidReportKey,
  tidySolidRects,
  type MeasurableElement,
} from "@/common/lib/solidRegions";

const VIEWPORT = { width: 1600, height: 900 };

type FakeOptions = {
  parent?: MeasurableElement | null;
  isSolidRoot?: boolean;
  isRendered?: boolean;
};

/** 자리를 정해 둔 가짜 요소를 만듭니다. */
function fakeElement(
  box: [number, number, number, number],
  { parent = null, isSolidRoot = false, isRendered = true }: FakeOptions = {},
): MeasurableElement {
  const [left, top, width, height] = box;
  const element: MeasurableElement = {
    getBoundingClientRect: () => ({ left, top, width, height }),
    // 자신이나 조상 가운데 표시가 붙은 것이 있으면 그것을 돌려줍니다.
    closest: () => (isSolidRoot ? element : (parent?.closest("") ?? null)),
    parentElement: parent,
    checkVisibility: () => isRendered,
  };
  return element;
}

describe("tidySolidRects", () => {
  it("화면 안으로 자르고 정수로 맞춥니다", () => {
    const rects = tidySolidRects(
      [
        { left: -10.5, top: 20.2, width: 110.5, height: 50.3 },
        { left: 1500, top: 850, width: 400, height: 400 },
      ],
      VIEWPORT,
    );

    expect(rects).toEqual([
      [0, 20, 100, 51],
      [1500, 850, 100, 50],
    ]);
  });

  it("넓이가 없거나 화면 밖에 있는 것은 뺍니다", () => {
    const rects = tidySolidRects(
      [
        { left: 0, top: 0, width: 0, height: 0 },
        { left: 2000, top: 10, width: 50, height: 50 },
        { left: 10, top: -80, width: 50, height: 50 },
      ],
      VIEWPORT,
    );

    expect(rects).toEqual([]);
  });

  it("다른 사각형 안에 든 것과 같은 것은 뺍니다", () => {
    const rects = tidySolidRects(
      [
        { left: 30, top: 100, width: 40, height: 20 },
        { left: 24, top: 84, width: 250, height: 200 },
        { left: 24, top: 84, width: 250, height: 200 },
        { left: 200, top: 250, width: 200, height: 100 },
      ],
      VIEWPORT,
    );

    expect(rects).toEqual([
      [24, 84, 250, 200],
      [200, 250, 200, 100],
    ]);
  });

  it("넣은 순서가 달라도 같은 결과를 냅니다", () => {
    const first = { left: 24, top: 84, width: 250, height: 120 };
    const second = { left: 24, top: 300, width: 380, height: 400 };

    expect(tidySolidRects([first, second], VIEWPORT)).toEqual(
      tidySolidRects([second, first], VIEWPORT),
    );
  });

  it("너무 많으면 넓은 것부터 남깁니다", () => {
    const boxes = Array.from({ length: MAX_SOLID_RECTS + 20 }, (_, index) => ({
      left: index * 3,
      top: 0,
      width: 2,
      height: index + 1,
    }));

    const rects = tidySolidRects(boxes, VIEWPORT);

    expect(rects).toHaveLength(MAX_SOLID_RECTS);
    // 가장 낮은(좁은) 스무 개가 빠집니다.
    expect(Math.min(...rects.map((rect) => rect[3]))).toBe(21);
  });
});

describe("measureSolidRects", () => {
  it("표시가 붙은 뿌리와 그 밖의 단추를 잽니다", () => {
    const panel = fakeElement([24, 84, 250, 200], { isSolidRoot: true });
    const buttonInPanel = fakeElement([30, 500, 80, 30], { parent: panel });
    const looseButton = fakeElement([1400, 24, 120, 44]);
    const root = { querySelectorAll: () => [panel, buttonInPanel, looseButton] };

    // 판 안의 단추는 굴러서 판 밖에 있어도 따로 재지 않습니다.
    expect(measureSolidRects(root, VIEWPORT)).toEqual([
      [1400, 24, 120, 44],
      [24, 84, 250, 200],
    ]);
  });

  it("뿌리 안에 든 뿌리도 바깥 뿌리가 대신합니다", () => {
    const outer = fakeElement([100, 100, 600, 400], { isSolidRoot: true });
    const inner = fakeElement([120, 900, 200, 200], { parent: outer, isSolidRoot: true });
    const root = { querySelectorAll: () => [outer, inner] };

    expect(measureSolidRects(root, VIEWPORT)).toEqual([[100, 100, 600, 400]]);
  });

  it("그려지지 않는 요소는 뺍니다", () => {
    const hidden = fakeElement([24, 84, 250, 200], { isSolidRoot: true, isRendered: false });
    const root = { querySelectorAll: () => [hidden] };

    expect(measureSolidRects(root, VIEWPORT)).toEqual([]);
  });
});

describe("solidReportKey", () => {
  it("내용이 같으면 같은 글을, 다르면 다른 글을 냅니다", () => {
    const report = { scale: 1.5, rects: [[24, 84, 250, 200] as const] };

    expect(solidReportKey(report)).toBe(solidReportKey({ ...report, rects: [...report.rects] }));
    expect(solidReportKey(report)).not.toBe(solidReportKey({ ...report, scale: 1 }));
    expect(solidReportKey(report)).not.toBe(solidReportKey({ scale: 1.5, rects: [] }));
  });
});

describe("readSolidRegionSink", () => {
  it("창을 띄운 쪽이 내놓은 함수로 알립니다", async () => {
    const send = vi.fn().mockResolvedValue(true);
    const sink = readSolidRegionSink({ pywebview: { api: { set_solid_regions: send } } });
    const report = { scale: 1, rects: [] };

    expect(sink).not.toBeNull();
    await sink?.(report);
    expect(send).toHaveBeenCalledWith(report);
  });

  it("브라우저로 연 화면에서는 없습니다", () => {
    expect(readSolidRegionSink(undefined)).toBeNull();
    expect(readSolidRegionSink({})).toBeNull();
    expect(readSolidRegionSink({ pywebview: {} })).toBeNull();
    expect(readSolidRegionSink({ pywebview: { api: {} } })).toBeNull();
    expect(readSolidRegionSink({ pywebview: { api: { set_solid_regions: "x" } } })).toBeNull();
  });
});
