/**
 * @file motion.ts
 * @description 움직임 줄이기 설정의 종류와, 고른 값을 실제로 줄일지로 정하는 계산입니다.
 * @module common/theme/motion
 */

/** 설정 창에서 고르는 움직임 줄이기. os는 운영체제의 설정을 따릅니다. 백엔드(shared/domain/ui.py)와 같습니다. */
export const MOTION_CHOICES = ["os", "reduced", "full"] as const;

export type MotionChoice = (typeof MOTION_CHOICES)[number];

export const DEFAULT_MOTION_CHOICE: MotionChoice = "os";

/** 화면에 입히는 움직임. */
export type MotionId = "reduced" | "full";

/** 움직임을 적어 두는 <html>의 속성 이름. 움직임을 줄이는 CSS의 선택자와 같아야 합니다. */
export const MOTION_ATTRIBUTE = "data-motion";

/** 운영체제가 움직임 줄이기를 켰는지 묻는 미디어 질의. */
export const PREFERS_REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

/**
 * 값이 설정 창에서 고를 수 있는 움직임 줄이기인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 고를 수 있는 값이면 true
 */
export function isMotionChoice(value: unknown): value is MotionChoice {
  return MOTION_CHOICES.some((choice) => choice === value);
}

/**
 * 고른 값을 화면에 입힐 움직임으로 정합니다.
 * @param {MotionChoice} choice - 설정에서 고른 값
 * @param {boolean} prefersReduced - 운영체제가 움직임 줄이기를 켰는지
 * @returns {MotionId} 화면에 입힐 움직임
 */
export function resolveMotion(choice: MotionChoice, prefersReduced: boolean): MotionId {
  if (choice !== "os") {
    return choice;
  }
  return prefersReduced ? "reduced" : "full";
}
