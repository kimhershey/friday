/**
 * @file userProfile.ts
 * @description 사용자 정보(부르는 이름)를 읽고, 적은 이름을 보낼 모양으로 다듬습니다.
 * @module features/settings/lib/userProfile
 */

import { CALL_NAME_MAX_LENGTH, type UserProfile } from "@/features/settings/types/userProfile";

/**
 * 백엔드가 준 사용자 정보를 읽습니다.
 * @param {unknown} data - 사용자 정보의 JSON
 * @returns {UserProfile | null} 읽은 정보. 모양이 다르면 null
 */
export function parseUserProfile(data: unknown): UserProfile | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const { call_name: callName } = data as Record<string, unknown>;
  return typeof callName === "string" ? { callName } : null;
}

/**
 * 칸에 적은 이름을 다듬습니다. 앞뒤 빈칸을 떼고, 이어진 빈칸은 하나로 줄입니다.
 * @param {string} text - 칸에 적은 글
 * @returns {string} 다듬은 이름
 */
export function trimCallName(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/**
 * 요청의 본문에서 부르는 이름만 골라냅니다. 값은 백엔드가 다시 확인합니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 본문
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 본문. 이름이 글이 아니거나 너무 길면 null
 */
export function sanitizeUserProfileBody(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const { call_name: callName } = body;
  if (typeof callName !== "string") {
    return null;
  }
  const trimmed = trimCallName(callName);
  if (trimmed.length > CALL_NAME_MAX_LENGTH) {
    return null;
  }
  return { call_name: trimmed };
}
