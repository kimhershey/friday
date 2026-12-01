/**
 * @file pickLabel.ts
 * @description 코드(오류, 상태, 이름)에 맞는 화면 문구를 고릅니다.
 * @module common/lib/pickLabel
 */

/**
 * 코드에 맞는 문구를 고릅니다.
 * @param {object} labels - 코드별 문구 묶음
 * @param {string} code - 오류, 상태, 이름의 코드
 * @param {string} fallback - 코드에 맞는 문구가 없을 때의 문구
 * @returns {string} 화면에 보일 문구
 */
export function pickLabel(labels: object, code: string, fallback: string): string {
  if (!Object.hasOwn(labels, code)) {
    return fallback;
  }
  const label: unknown = (labels as Record<string, unknown>)[code];
  return typeof label === "string" ? label : fallback;
}
