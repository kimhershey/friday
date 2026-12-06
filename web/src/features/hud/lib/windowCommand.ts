/**
 * @file windowCommand.ts
 * @description 상태 스트림이 준 "기능 창을 열거나 닫으라"는 알림의 모양을 확인해 읽습니다(UI-17).
 * @module features/hud/lib/windowCommand
 */

import { isRecord } from "@/common/lib/apiError";
import {
  AVAILABLE_WINDOWS,
  WINDOW_BY_COMMAND_NAME,
  type FeatureWindowId,
  type OpenWindow,
} from "@/features/hud/types/windows";

/** 알림을 읽은 결과: 열 창, 닫으라는 뜻의 null. */
export type WindowCommand = { window: FeatureWindowId | null };

/**
 * 기능 창을 열거나 닫으라는 알림을 읽습니다.
 * @param {unknown} data - 상태 스트림의 window 사건 내용
 * @returns {WindowCommand | null} 열 창이나 닫으라는 뜻. 모양이 다르거나 열 수 없는 창이면 null
 */
export function parseWindowCommand(data: unknown): WindowCommand | null {
  if (!isRecord(data)) {
    return null;
  }
  // 창의 이름이 비어 있으면 열려 있는 기능 창을 닫으라는 뜻입니다.
  if (data.window === null) {
    return { window: null };
  }
  if (typeof data.window !== "string" || !Object.hasOwn(WINDOW_BY_COMMAND_NAME, data.window)) {
    return null;
  }
  const window = WINDOW_BY_COMMAND_NAME[data.window];
  if (!AVAILABLE_WINDOWS.includes(window)) {
    return null;
  }
  return { window };
}

/**
 * 알림대로 바꾼 뒤에 떠 있을 창을 정합니다. 닫으라는 알림은 기능 창만 닫고 메뉴는 그대로 둡니다.
 * @param {OpenWindow} current - 지금 떠 있는 창
 * @param {WindowCommand} command - 읽은 알림
 * @returns {OpenWindow} 바꾼 뒤에 떠 있을 창
 */
export function applyWindowCommand(current: OpenWindow, command: WindowCommand): OpenWindow {
  if (command.window !== null) {
    return command.window;
  }
  if (current === "menu") {
    return current;
  }
  return null;
}
