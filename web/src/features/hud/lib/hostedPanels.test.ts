/**
 * @file hostedPanels.test.ts
 * @description 판마다 따로 띄운 창의 처음 자리와 크기, 창끼리 주고받는 값의 읽기를 확인합니다.
 * @module features/hud/lib/hostedPanels.test
 */

import { describe, expect, it } from "vitest";

import { PANEL_IDS } from "@/common/lib/screenView";
import {
  PANEL_HOMES,
  chatFrameSize,
  parseChatRequest,
  parseOpenWindow,
  parseStackHeight,
  resizeRoom,
  secondaryFrameSize,
} from "@/features/hud/lib/hostedPanels";

const SCREEN = { width: 2560, height: 1392 };

describe("PANEL_HOMES", () => {
  it("판마다 처음 자리가 있고, 같은 쌓음 안에서는 차례가 겹치지 않는다", () => {
    const seen = new Set<string>();
    for (const panelId of PANEL_IDS) {
      const home = PANEL_HOMES[panelId];
      if (home.stack === null) {
        continue;
      }
      const slot = `${home.stack}:${home.order}`;
      expect(seen.has(slot)).toBe(false);
      seen.add(slot);
    }
  });
});

describe("chatFrameSize", () => {
  it("평소에는 내용의 높이를 따르되, 위의 판들 아래에 남은 높이를 넘지 않는다", () => {
    const size = chatFrameSize({
      screen: SCREEN,
      isExpanded: false,
      isAtHome: true,
      heightAbove: 500,
    });

    expect(size).toEqual({ width: 380, height: undefined, maxHeight: 1392 - 84 - 500 - 24 });
  });

  it("넓혀 보면 가운데 마크를 가리지 않는 폭까지 넓히고 남는 높이를 다 쓴다", () => {
    const wide = chatFrameSize({ screen: SCREEN, isExpanded: true, isAtHome: true, heightAbove: 0 });
    expect(wide).toEqual({ width: 640, height: 1284, maxHeight: 1284 });

    const narrow = chatFrameSize({
      screen: { width: 1280, height: 720 },
      isExpanded: true,
      isAtHome: true,
      heightAbove: 0,
    });
    expect(narrow.width).toBe(440);
  });

  it("옮긴 자리에서는 위의 판들을 셈하지 않는다", () => {
    const size = chatFrameSize({
      screen: SCREEN,
      isExpanded: false,
      isAtHome: false,
      heightAbove: 500,
    });

    expect(size.maxHeight).toBe(1392 - 84 - 24);
  });

  it("낮은 화면에서도 제목 줄과 글을 적는 칸이 보이는 높이는 남긴다", () => {
    const size = chatFrameSize({
      screen: { width: 1280, height: 600 },
      isExpanded: false,
      isAtHome: true,
      heightAbove: 560,
    });

    expect(size.maxHeight).toBe(220);
  });
});

describe("resizeRoom", () => {
  const screen = { width: 1920, height: 1040 };

  it("lets a moved window grow to the whole monitor", () => {
    expect(resizeRoom(screen, false, 300)).toEqual({ width: 1920, height: 1040 });
  });

  it("keeps a window at its first place inside the margins and below the panels above", () => {
    expect(resizeRoom(screen, true, 0)).toEqual({ width: 1872, height: 932 });
    expect(resizeRoom(screen, true, 300)).toEqual({ width: 1872, height: 632 });
  });
});

describe("secondaryFrameSize", () => {
  it("보조 모니터의 판은 한 화면에 그리던 때의 너비로 뜨고, 높이는 위아래 여백을 뺀 데까지다", () => {
    const screen = { width: 1920, height: 1040 };

    expect(secondaryFrameSize("side_jobs", screen)).toEqual({ width: 480, maxHeight: 932 });
    expect(secondaryFrameSize("side_activity", screen)).toEqual({ width: 576, maxHeight: 932 });
  });

  it("좁은 모니터에서는 두 판이 겹치지 않게 화면의 반까지만 차지한다", () => {
    const narrow = { width: 1000, height: 700 };

    expect(secondaryFrameSize("side_jobs", narrow).width).toBe(464);
    expect(secondaryFrameSize("side_activity", narrow).width).toBe(464);
  });

  it("아주 작은 모니터에서도 가장 작은 크기 아래로 줄지 않는다", () => {
    expect(secondaryFrameSize("side_jobs", { width: 300, height: 150 })).toEqual({
      width: 200,
      maxHeight: 120,
    });
  });
});

describe("PANEL_HOMES의 보조 모니터 판", () => {
  it("작업 판은 왼쪽 위에, 활동 기록 판은 오른쪽 위에 놓이고 주 모니터의 쌓음과 섞이지 않는다", () => {
    expect(PANEL_HOMES.side_jobs).toEqual({ align: "left", x: 24, y: 84, stack: "side_left", order: 0 });
    expect(PANEL_HOMES.side_activity).toEqual({
      align: "right",
      x: 24,
      y: 84,
      stack: "side_right",
      order: 0,
    });
  });
});

describe("parseOpenWindow", () => {
  it("메뉴, 기능 창, 닫힘을 읽는다", () => {
    expect(parseOpenWindow({ window: "menu" })).toEqual({ window: "menu" });
    expect(parseOpenWindow({ window: "trainingData" })).toEqual({ window: "trainingData" });
    expect(parseOpenWindow({ window: null })).toEqual({ window: null });
  });

  it("모르는 창이나 다른 모양은 읽지 않는다", () => {
    expect(parseOpenWindow({ window: "calculator" })).toBeNull();
    expect(parseOpenWindow({})).toBeNull();
    expect(parseOpenWindow("menu")).toBeNull();
  });
});

describe("parseStackHeight", () => {
  it("0 이상의 높이를 읽는다", () => {
    expect(parseStackHeight({ height: 212 })).toEqual({ height: 212 });
    expect(parseStackHeight({ height: 0 })).toEqual({ height: 0 });
  });

  it("음수나 수가 아닌 값은 읽지 않는다", () => {
    expect(parseStackHeight({ height: -1 })).toBeNull();
    expect(parseStackHeight({ height: "212" })).toBeNull();
    expect(parseStackHeight({ height: Number.NaN })).toBeNull();
    expect(parseStackHeight(null)).toBeNull();
  });
});

describe("parseChatRequest", () => {
  it("보낼 말을 읽는다", () => {
    expect(parseChatRequest({ text: "퇴근 모드 실행해 줘" })).toEqual({ text: "퇴근 모드 실행해 줘" });
  });

  it("빈 말, 너무 긴 말, 다른 모양은 읽지 않는다", () => {
    expect(parseChatRequest({ text: "   " })).toBeNull();
    expect(parseChatRequest({ text: "가".repeat(4001) })).toBeNull();
    expect(parseChatRequest({ text: 3 })).toBeNull();
    expect(parseChatRequest("hello")).toBeNull();
  });
});
