/**
 * @file operatingMark.test.ts
 * @description 조작 중인 창의 표시 — 사건 읽기와, 실제 화소를 화면의 자리로 옮기는 셈의 테스트입니다.
 * @module features/operating-mark/lib/operatingMark.test
 */

import { describe, expect, it } from "vitest";

import {
  FRAME_MARGIN,
  displayName,
  toFrameBox,
} from "@/features/operating-mark/lib/operatingFrame";
import { parseOperatingStatus } from "@/features/operating-mark/lib/operatingMarkParse";
import type { OperatingWindow, ScreenView } from "@/features/operating-mark/types/operatingMark";

const FULL_HD: ScreenView = {
  originX: 0,
  originY: 0,
  scale: 1,
  width: 1920,
  height: 1080,
};

const EXPLORER: OperatingWindow = {
  name: "파일 탐색기",
  left: 1100,
  top: 150,
  width: 360,
  height: 396,
};

describe("parseOperatingStatus", () => {
  it("창이 있는 사건을 읽는다", () => {
    const status = parseOperatingStatus({ window: { ...EXPLORER } });

    expect(status).toEqual({ window: EXPLORER });
  });

  it("표시를 지우는 사건을 읽는다", () => {
    expect(parseOperatingStatus({ window: null })).toEqual({ window: null });
  });

  it("모양이 다른 사건은 버린다", () => {
    expect(parseOperatingStatus("operating")).toBeNull();
    expect(parseOperatingStatus({ window: { name: "메모장", left: "0" } })).toBeNull();
    expect(parseOperatingStatus({ window: { ...EXPLORER, width: 0 } })).toBeNull();
  });
});

describe("toFrameBox", () => {
  it("배율이 1이면 창보다 여백만큼 넓은 테두리를 그린다(시안의 자리)", () => {
    const box = toFrameBox(EXPLORER, FULL_HD);

    expect(box).toEqual({
      left: 1092,
      top: 142,
      width: 376,
      height: 412,
      isLabelInside: false,
    });
  });

  it("배율이 1.5인 화면에서는 실제 화소를 CSS 화소로 줄인다", () => {
    const view: ScreenView = {
      originX: 0,
      originY: 0,
      scale: 1.5,
      width: 1280,
      height: 720,
    };
    const target: OperatingWindow = {
      name: "메모장",
      left: 300,
      top: 150,
      width: 600,
      height: 450,
    };

    const box = toFrameBox(target, view);

    expect(box).toEqual({
      left: 200 - FRAME_MARGIN,
      top: 100 - FRAME_MARGIN,
      width: 400 + FRAME_MARGIN * 2,
      height: 300 + FRAME_MARGIN * 2,
      isLabelInside: false,
    });
  });

  it("왼쪽 모니터처럼 음수 자리에서 시작하는 화면에서도 그 화면의 자리로 옮긴다", () => {
    const view: ScreenView = {
      originX: -1920,
      originY: 0,
      scale: 1,
      width: 1920,
      height: 1080,
    };
    const target: OperatingWindow = {
      name: "Chrome",
      left: -1820,
      top: 200,
      width: 800,
      height: 600,
    };

    const box = toFrameBox(target, view);

    expect(box).toEqual({
      left: 92,
      top: 192,
      width: 816,
      height: 616,
      isLabelInside: false,
    });
  });

  it("다른 모니터에 있는 창은 그리지 않는다", () => {
    const target: OperatingWindow = {
      name: "Chrome",
      left: 2000,
      top: 100,
      width: 800,
      height: 600,
    };

    expect(toFrameBox(target, FULL_HD)).toBeNull();
  });

  it("화면을 가득 채운 창은 화면 안으로 잘라 내고 꼬리표를 안쪽에 둔다", () => {
    const target: OperatingWindow = {
      name: "Word",
      left: 0,
      top: 0,
      width: 1920,
      height: 1080,
    };

    const box = toFrameBox(target, FULL_HD);

    expect(box).toEqual({
      left: 0,
      top: 0,
      width: 1920,
      height: 1080,
      isLabelInside: true,
    });
  });

  it("두 모니터에 걸친 창은 이 화면에 걸친 부분만 그린다", () => {
    const target: OperatingWindow = {
      name: "Word",
      left: 1700,
      top: 300,
      width: 600,
      height: 400,
    };

    const box = toFrameBox(target, FULL_HD);

    expect(box).toEqual({
      left: 1692,
      top: 292,
      width: 228,
      height: 416,
      isLabelInside: false,
    });
  });

  it("화면의 크기나 배율을 모르면 그리지 않는다", () => {
    expect(toFrameBox(EXPLORER, { ...FULL_HD, scale: 0 })).toBeNull();
    expect(toFrameBox(EXPLORER, { ...FULL_HD, width: 0 })).toBeNull();
  });
});

describe("displayName", () => {
  it("실행 파일의 확장자를 뺀다", () => {
    expect(displayName("WINWORD.EXE")).toBe("WINWORD");
    expect(displayName(" notepad.exe ")).toBe("notepad");
  });

  it("보통의 이름은 그대로 둔다", () => {
    expect(displayName("파일 탐색기")).toBe("파일 탐색기");
  });
});
