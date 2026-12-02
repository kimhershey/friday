/**
 * @file operatingMarkParse.ts
 * @description 상태 스트림이 준 조작 중인 창의 모양을 확인해 읽습니다.
 * @module features/operating-mark/lib/operatingMarkParse
 */

import { isRecord } from "@/common/lib/apiError";
import type { OperatingWindow } from "@/features/operating-mark/types/operatingMark";

/** 읽은 결과. 표시할 창이 없으면 window가 null입니다. */
export type OperatingStatus = {
  window: OperatingWindow | null;
};

/**
 * 창 하나를 읽습니다.
 * @param {unknown} data - 창의 JSON
 * @returns {OperatingWindow | null} 읽은 창. 모양이 다르면 null
 */
function parseWindow(data: unknown): OperatingWindow | null {
  if (!isRecord(data)) {
    return null;
  }
  const { name, left, top, width, height } = data;
  const numbers = [left, top, width, height];
  const hasNumbers = numbers.every((value) => typeof value === "number" && Number.isFinite(value));
  if (typeof name !== "string" || !hasNumbers) {
    return null;
  }
  // 크기가 없는 창은 그릴 것이 없습니다.
  if ((width as number) <= 0 || (height as number) <= 0) {
    return null;
  }
  return {
    name,
    left: left as number,
    top: top as number,
    width: width as number,
    height: height as number,
  };
}

/**
 * 조작 중인 창의 표시를 읽습니다.
 * @param {unknown} data - operating 사건의 JSON
 * @returns {OperatingStatus | null} 읽은 값. 사건의 모양이 다르면 null
 */
export function parseOperatingStatus(data: unknown): OperatingStatus | null {
  if (!isRecord(data)) {
    return null;
  }
  if (data.window === null || data.window === undefined) {
    return { window: null };
  }
  const window = parseWindow(data.window);
  if (window === null) {
    return null;
  }
  return { window };
}
