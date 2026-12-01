/**
 * @file markGeometry.ts
 * @description 가운데 마크(원형 막대 고리)의 자리와 크기입니다. 값은 시안(2판, Mark)의 그림 좌표 그대로입니다.
 * @module features/voice-status/lib/markGeometry
 *
 * 그림 좌표는 가운데가 (100, 100)이고 바탕 원의 반지름이 119인 정사각형(-20~220)입니다.
 */

/** 그림 좌표의 범위(SVG viewBox). */
export const MARK_VIEW_BOX = "-20 -20 240 240";

/** 그림의 가운데. */
export const MARK_CENTER = 100;

/** 방사형 막대의 수. 3도마다 하나입니다. */
export const BAR_COUNT = 120;

/** 막대가 시작하는 반지름(고리 바로 바깥). */
export const BAR_INNER_RADIUS = 56;

/** 막대의 가장 짧은 길이(눈금처럼 보이는 길이). */
export const BAR_MIN_LENGTH = 5;

/** 막대의 가장 긴 길이. */
export const BAR_MAX_LENGTH = 40;

/** 바깥 눈금의 수. 후속 대기 중에 차례로 꺼집니다(VO-06). */
export const TICK_COUNT = 72;

/** 바깥 눈금의 안쪽과 바깥쪽 반지름. */
export const TICK_INNER_RADIUS = 105;
export const TICK_OUTER_RADIUS = 108;

/**
 * 막대나 눈금 하나가 놓이는 각도(도)를 셉니다. 위쪽이 0이고 시계 방향으로 돕니다.
 * @param {number} index - 몇 번째인지(0부터)
 * @param {number} count - 고리에 놓이는 전체 수
 * @returns {number} 각도(도)
 */
export function angleAt(index: number, count: number): number {
  return (index * 360) / count;
}

/**
 * 막대의 길이를 그림 좌표의 끝 자리(y2)로 바꿉니다. 막대는 위쪽을 향해 그린 뒤 돌려 놓습니다.
 * @param {number} length - 막대의 길이
 * @returns {number} 가운데를 원점으로 한 끝 자리의 y 값
 */
export function barEndY(length: number): number {
  const clamped = Math.min(BAR_MAX_LENGTH, Math.max(0, length));
  return -(BAR_INNER_RADIUS + clamped);
}

/**
 * 가운데에 쓰는 글자를 만듭니다. 이름의 글자 사이에 점을 찍습니다(FRIDAY → F.R.I.D.A.Y).
 * @param {string} name - 설정의 비서 이름
 * @returns {string} 마크에 쓰는 글자
 */
export function formatMarkLetters(name: string): string {
  return Array.from(name.trim()).join(".");
}
