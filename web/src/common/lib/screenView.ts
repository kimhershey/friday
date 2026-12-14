/**
 * @file screenView.ts
 * @description 호스트 에이전트가 띄운 창이 주소에 적는 화면의 보기(view)를 읽습니다(UI-10, UI-13).
 * @module common/lib/screenView
 *
 * 같은 화면을 브라우저와 호스트 에이전트의 창이 함께 쓰므로, 창 안에서만 달라지는 것은 주소의 `view`로 가립니다.
 */

/** 보기를 적는 주소의 이름 */
export const SCREEN_VIEW_PARAM = "view";

/** 프라이데이 화면을 투명한 창 안에 그리는 보기. 문서의 바탕을 비워 뒤의 창이 막 너머로 비칩니다. */
export const WINDOW_VIEW = "window";

/** 보조 모니터에 고른 판과 조작 중인 창의 표시만 그리는 보기(UI-11). 프라이데이 화면의 주소에 씁니다. */
export const SIDE_VIEW = "side";

/**
 * 판마다 창을 따로 띄울 때 보조 모니터에 조작 중인 창의 표시만 그리는 보기(UI-11, UX-01~03).
 * 작업 판과 활동 기록 판은 저마다의 작은 창(side_jobs, side_activity)이 그립니다.
 */
export const SIDE_MARK_VIEW = "side_mark";

/** 상태 표시 화면에서 마크 없이 막만 그리는 보기. 주 모니터가 아닌 모니터에 씁니다. */
export const VEIL_VIEW = "veil";

/** 판이나 기능 창 하나만 작은 창 안에 그리는 보기(UX-01~03). 어느 판인지는 `id`로 적습니다. */
export const PANEL_VIEW = "panel";

/** 판의 이름을 적는 주소의 이름 */
export const PANEL_ID_PARAM = "id";

/**
 * 저마다 작은 창에 그리는 판의 이름. 호스트 에이전트(shared/domain/display.py의 PANEL_WINDOW_IDS)와 같습니다.
 * - system, recent, chat: 시스템 판, 최근 수행 판, 대화 판
 * - dock: 메뉴와 최소화 단추
 * - notices: 알림 판과 승인 판
 * - float: 메뉴와 기능 창(한 번에 하나)
 * - setup: 첫 설정 화면
 * - side_jobs, side_activity: 보조 모니터의 작업 판과 활동 기록 판(SIDE_PANEL_WINDOW_IDS)
 */
export const PANEL_IDS = [
  "system",
  "recent",
  "chat",
  "dock",
  "notices",
  "float",
  "setup",
  "side_jobs",
  "side_activity",
] as const;

export type PanelId = (typeof PANEL_IDS)[number];

/** 보조 모니터에 저마다 작은 창으로 띄우는 판의 이름 */
export type SideMonitorPanelId = Extract<PanelId, "side_jobs" | "side_activity">;

/** 주소에서 읽은 값 하나. 같은 이름을 여러 번 적으면 목록이 됩니다. */
export type SearchValue = string | string[] | undefined;

/**
 * 주소에 적힌 보기가 이 보기인지 확인합니다. 한 번만, 정확히 적혀 있어야 합니다.
 * @param {SearchValue} value - 주소에서 읽은 값
 * @param {string} view - 확인할 보기
 * @returns {boolean} 이 보기이면 true
 */
export function hasView(value: SearchValue, view: string): boolean {
  return typeof value === "string" && value === view;
}

/**
 * 주소에 적힌 판의 이름을 읽습니다. 한 번만, 아는 이름으로 적혀 있어야 합니다.
 * @param {SearchValue | null} value - 주소에서 읽은 값
 * @returns {PanelId | null} 판의 이름. 모르는 이름이면 null
 */
export function readPanelId(value: SearchValue | null): PanelId | null {
  if (typeof value !== "string") {
    return null;
  }
  return PANEL_IDS.find((panelId) => panelId === value) ?? null;
}
