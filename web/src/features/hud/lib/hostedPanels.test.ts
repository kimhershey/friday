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
  sideMonitorHome,
  sideMonitorPanelMaxHeight,
} from "@/features/hud/lib/hostedPanels";

const SCREEN = { width: 2560, height: 1392 };

describe("PANEL_HOMES", () => {
  it("알림과 승인은 메뉴와 기능 창 아래에 쌓여, 알림이 떠도 열린 메뉴가 밀리지 않는다", () => {
    expect(PANEL_HOMES.notices.stack).toBe(PANEL_HOMES.float.stack);
    expect(PANEL_HOMES.notices.order).toBeGreaterThan(PANEL_HOMES.float.order);
  });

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

describe("sideMonitorHome", () => {
  it("넓은 보조 모니터에서는 작업 판을 왼쪽 위에, 활동 기록 판을 오른쪽 위에 놓는다", () => {
    expect(sideMonitorHome("side_jobs", 1920)).toEqual(PANEL_HOMES.side_jobs);
    expect(sideMonitorHome("side_activity", 1920)).toEqual(PANEL_HOMES.side_activity);
  });

  it("세로로 세운 모니터처럼 좁으면 두 판을 왼쪽에 위아래로 쌓아 겹치지 않게 한다", () => {
    const jobs = sideMonitorHome("side_jobs", 1080);
    const activity = sideMonitorHome("side_activity", 1080);

    expect(jobs.align).toBe("left");
    expect(activity.align).toBe("left");
    expect(jobs.stack).not.toBeNull();
    expect(activity.stack).toBe(jobs.stack);
    expect(jobs.order).toBeLessThan(activity.order);
    // 주 모니터의 쌓음과 이름이 달라야, 같은 모니터에 놓여도 서로의 자리를 밀지 않습니다.
    expect(jobs.stack).not.toBe(PANEL_HOMES.system.stack);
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

describe("sideMonitorPanelMaxHeight", () => {
  it("세로로 긴 보조 모니터에서도 처음 판은 기능 창의 높이 한도를 넘지 않는다", () => {
    // 1080×1920 세로 모니터: 쓸 수 있는 높이는 1920 - 84 - 24 = 1812
    expect(sideMonitorPanelMaxHeight(1812, false)).toBe(752);
  });

  it("낮은 모니터에서는 쓸 수 있는 높이까지만 둔다", () => {
    expect(sideMonitorPanelMaxHeight(600, false)).toBe(600);
  });

  it("모서리를 끌어 크기를 정한 판은 그 크기를 줄이지 않는다", () => {
    expect(sideMonitorPanelMaxHeight(1812, true)).toBe(1812);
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
