/**
 * @file visualContent.ts
 * @description "눈으로 봐야 할 내용이 생기면" 할 일을 읽고, 값이 아는 낱말인지 확인합니다.
 * @module features/settings/lib/visualContent
 */

import {
  VISUAL_CONTENT_ACTIONS,
  type VisualContentAction,
} from "@/features/settings/types/visualContent";

/**
 * 값이 눈으로 봐야 할 내용이 생겼을 때 할 일의 낱말인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정해 둔 낱말 가운데 하나면 true
 */
export function isVisualContentAction(value: unknown): value is VisualContentAction {
  return VISUAL_CONTENT_ACTIONS.some((action) => action === value);
}

/**
 * 백엔드가 준 할 일을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {VisualContentAction | null} 읽은 할 일. 모양이 다르면 null
 */
export function parseVisualContent(data: unknown): VisualContentAction | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const { action } = data as Record<string, unknown>;
  return isVisualContentAction(action) ? action : null;
}
