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

/** 상태 표시 화면에서 마크 없이 막만 그리는 보기. 주 모니터가 아닌 모니터에 씁니다. */
export const VEIL_VIEW = "veil";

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
