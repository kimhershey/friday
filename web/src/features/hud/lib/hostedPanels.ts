/**
 * @file hostedPanels.ts
 * @description 판마다 따로 띄운 창의 처음 자리와 크기, 창끼리 주고받는 값의 읽기입니다(UX-01~03).
 * @module features/hud/lib/hostedPanels
 *
 * 처음 자리는 한 화면에 그리던 때의 자리(시안 Shell)와 같습니다. 왼쪽에는 시스템 판, 최근 수행 판, 대화 판이
 * 위에서 아래로, 오른쪽에는 단추 줄, 알림과 승인, 메뉴와 기능 창이 위에서 아래로 쌓입니다.
 * 쌓음에 든 창은 창을 띄운 쪽(호스트 에이전트)이 서로 가리지 않게 차례로 놓습니다.
 * 보조 모니터의 작업 판과 활동 기록 판은 보조 모니터의 왼쪽 위와 오른쪽 위에 놓입니다(UI-11).
 */

import type { ScreenArea } from "@/common/hooks/useAvailableScreen";
import type { FrameSize } from "@/common/lib/frameResize";
import type { HostHome } from "@/common/lib/hostWindow";
import type { PanelId, SidePanelId } from "@/common/lib/screenView";
import { FEATURE_WINDOWS, type OpenWindow } from "@/features/hud/types/windows";

/** 화면의 가장자리에서 띄우는 거리(시안 Shell: 옆 24px, 위 84px, 아래 24px). */
const EDGE = 24;
const TOP = 84;

/** 같은 쌓음에 든 창 사이의 틈. 창을 띄운 쪽(panel_layout.STACK_GAP)과 같습니다. */
export const STACK_GAP = 14;

/** 시스템 판과 최근 수행 판의 너비, 대화 판의 너비, 알림과 승인의 너비(시안 Shell과 Notice). */
export const SIDE_PANEL_WIDTH = 250;
export const CHAT_WIDTH = 380;
export const NOTICES_WIDTH = 536;

/** 보조 모니터의 작업 판과 활동 기록 판의 너비(한 화면에 그리던 때와 같음). */
const SECONDARY_PANEL_WIDTHS: Readonly<Record<SidePanelId, number>> = {
  side_jobs: 480,
  side_activity: 576,
};

/** 보조 모니터의 두 판이 처음 자리에서 서로 겹치지 않게, 화면의 반에서 빼는 폭(옆 여백 24px과 가운데 틈의 반). */
const SECONDARY_HALF_CLEARANCE = 36;

/** 넓혀 본 대화 판의 너비 한도와, 가운데 마크를 가리지 않게 화면의 반에서 빼는 폭. */
const CHAT_EXPANDED_MAX_WIDTH = 640;
const MARK_CLEARANCE = 200;

/** 대화 판이 줄어들어도 남기는 높이. 제목 줄과 글을 적는 칸이 보이는 높이입니다. */
const CHAT_MIN_HEIGHT = 220;

/** 모서리를 끌어 줄일 수 있는 가장 작은 크기(UX-02). 제목 줄과 내용 한두 줄이 보이는 크기입니다. */
export const SIDE_PANEL_MIN_SIZE: FrameSize = { width: 200, height: 120 };
export const CHAT_MIN_SIZE: FrameSize = { width: 300, height: CHAT_MIN_HEIGHT };
export const FLOAT_MIN_SIZE: FrameSize = { width: 360, height: 240 };

/** 판마다의 처음 자리. */
export const PANEL_HOMES: Readonly<Record<PanelId, HostHome>> = {
  system: { align: "left", x: EDGE, y: TOP, stack: "left", order: 0 },
  recent: { align: "left", x: EDGE, y: TOP, stack: "left", order: 1 },
  chat: { align: "left", x: EDGE, y: TOP, stack: "left", order: 2 },
  dock: { align: "right", x: EDGE, y: EDGE, stack: "right", order: 0 },
  notices: { align: "right", x: EDGE, y: TOP, stack: "right", order: 1 },
  float: { align: "right", x: EDGE, y: TOP, stack: "right", order: 2 },
  setup: { align: "left", x: 0, y: 0, stack: null, order: 0 },
  // 보조 모니터의 판: 처음 자리는 창을 띄운 쪽이 보조 모니터에서 잽니다.
  side_jobs: { align: "left", x: EDGE, y: TOP, stack: "side_left", order: 0 },
  side_activity: { align: "right", x: EDGE, y: TOP, stack: "side_right", order: 0 },
};

export type ChatFrameInputs = {
  /** 창이 놓인 모니터에서 쓸 수 있는 자리 */
  screen: ScreenArea;
  /** 넓혀 보는지 */
  isExpanded: boolean;
  /** 처음 자리에 있는지(옮긴 적이 없는지) */
  isAtHome: boolean;
  /** 처음 자리의 쌓음에서 대화 판 위에 놓인 판들이 차지하는 높이(판 사이의 틈 포함) */
  heightAbove: number;
};

export type ChatFrameSize = {
  width: number;
  /** 정해진 높이. 내용의 높이를 따르면 undefined */
  height: number | undefined;
  /** 높이의 한도. 넘치면 메시지 목록이 줄어듭니다. */
  maxHeight: number;
};

/**
 * 대화 판의 창이 차지할 크기를 정합니다.
 * @param {ChatFrameInputs} inputs - 화면의 크기, 넓혀 보는지, 처음 자리인지, 위의 판들이 차지하는 높이
 * @returns {ChatFrameSize} 너비, 높이, 높이의 한도
 */
export function chatFrameSize(inputs: ChatFrameInputs): ChatFrameSize {
  const { screen, isExpanded, isAtHome, heightAbove } = inputs;
  // 처음 자리에서는 위의 판들 아래부터 화면의 아래 여백까지, 옮긴 자리에서는 화면의 위아래 여백만 뺍니다.
  const taken = isAtHome ? TOP + heightAbove + EDGE : TOP + EDGE;
  const maxHeight = Math.max(CHAT_MIN_HEIGHT, screen.height - taken);
  if (!isExpanded) {
    return { width: CHAT_WIDTH, height: undefined, maxHeight };
  }
  // 넓혀 보기: 가운데 마크를 가리지 않는 폭까지 넓히고, 남는 높이를 다 씁니다.
  const widest = Math.max(CHAT_WIDTH, Math.floor(screen.width / 2) - MARK_CLEARANCE);
  return { width: Math.min(CHAT_EXPANDED_MAX_WIDTH, widest), height: maxHeight, maxHeight };
}

export type SecondaryFrameSize = {
  /** 처음 너비 */
  width: number;
  /** 높이의 한도. 넘치면 판의 내용을 안에서 굴립니다. */
  maxHeight: number;
};

/**
 * 보조 모니터의 판의 창이 처음에 차지할 크기를 정합니다. 한 화면에 그리던 때와 같은 크기입니다.
 * @param {SidePanelId} panelId - 작업 판이나 활동 기록 판
 * @param {ScreenArea} screen - 창이 놓인 모니터에서 쓸 수 있는 자리
 * @returns {SecondaryFrameSize} 너비와 높이의 한도
 */
export function secondaryFrameSize(panelId: SidePanelId, screen: ScreenArea): SecondaryFrameSize {
  // 좁은 모니터에서는 두 판이 겹치지 않게 화면의 반까지만 차지합니다.
  const half = Math.floor(screen.width / 2) - SECONDARY_HALF_CLEARANCE;
  const width = Math.max(SIDE_PANEL_MIN_SIZE.width, Math.min(SECONDARY_PANEL_WIDTHS[panelId], half));
  const maxHeight = Math.max(SIDE_PANEL_MIN_SIZE.height, screen.height - TOP - EDGE);
  return { width, maxHeight };
}

/**
 * 모서리를 끌어 키울 수 있는 가장 큰 크기를 정합니다(UX-02).
 *
 * 처음 자리의 판은 모니터 밖으로 넘치면 창을 띄운 쪽이 안으로 끌어 올리므로, 끄는 동안 창이 움직이지 않게
 * 남은 자리까지만 키웁니다. 옮겨 둔 창은 모니터에서 쓸 수 있는 자리까지 키웁니다.
 * @param {ScreenArea} screen - 창이 놓인 모니터에서 쓸 수 있는 자리
 * @param {boolean} isAtHome - 처음 자리에 있는지(옮긴 적이 없는지)
 * @param {number} heightAbove - 처음 자리의 쌓음에서 이 판 위에 놓인 판들이 차지하는 높이(판 사이의 틈 포함)
 * @returns {FrameSize} 가장 큰 크기
 */
export function resizeRoom(screen: ScreenArea, isAtHome: boolean, heightAbove: number): FrameSize {
  if (!isAtHome) {
    return { width: screen.width, height: screen.height };
  }
  return {
    width: screen.width - EDGE * 2,
    height: screen.height - TOP - heightAbove - EDGE,
  };
}

/**
 * 값이 메뉴나 기능 창의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 메뉴나 기능 창의 이름이면 true
 */
function isWindowId(value: unknown): value is Exclude<OpenWindow, null> {
  return value === "menu" || FEATURE_WINDOWS.some((windowId) => windowId === value);
}

/**
 * 창끼리 주고받는, 열린(또는 열어 달라는) 창의 값을 읽습니다.
 * @param {unknown} value - `{ window: 이름 | null }`
 * @returns {{ window: OpenWindow } | null} 읽은 값. 모양이 다르면 null
 */
export function parseOpenWindow(value: unknown): { window: OpenWindow } | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const { window: windowId } = value as Record<string, unknown>;
  if (windowId === null) {
    return { window: null };
  }
  return isWindowId(windowId) ? { window: windowId } : null;
}

/**
 * 창끼리 주고받는, 쌓음에서 차지하는 높이를 읽습니다.
 * @param {unknown} value - `{ height: CSS 화소 }`
 * @returns {{ height: number } | null} 읽은 값. 모양이 다르면 null
 */
export function parseStackHeight(value: unknown): { height: number } | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const { height } = value as Record<string, unknown>;
  if (typeof height !== "number" || !Number.isFinite(height) || height < 0) {
    return null;
  }
  return { height };
}

/** 대화 판에 대신 적어 보내는 말의 길이 한도. */
const CHAT_REQUEST_MAX_LENGTH = 4000;

/**
 * 창끼리 주고받는, 대화 판에 대신 적어 보낼 말을 읽습니다.
 * @param {unknown} value - `{ text: 글 }`
 * @returns {{ text: string } | null} 읽은 값. 비었거나 모양이 다르면 null
 */
export function parseChatRequest(value: unknown): { text: string } | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const { text } = value as Record<string, unknown>;
  if (typeof text !== "string" || text.trim() === "" || text.length > CHAT_REQUEST_MAX_LENGTH) {
    return null;
  }
  return { text };
}
