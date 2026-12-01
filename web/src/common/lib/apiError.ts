/**
 * @file apiError.ts
 * @description 오류 응답의 모양을 확인해 읽습니다. 웹 서버와 브라우저가 함께 씁니다.
 * @module common/lib/apiError
 */

import type { ApiError, ApiErrorData } from "@/common/types/api";

/**
 * 값이 null이 아닌 객체인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 객체이면 true
 */
export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * 오류에 딸린 값에서 숫자와 글만 남깁니다.
 * @param {unknown} value - 응답의 data 항목
 * @returns {ApiErrorData | undefined} 읽은 값. 없으면 undefined
 */
function parseErrorData(value: unknown): ApiErrorData | undefined {
  if (!isRecord(value)) {
    return undefined;
  }
  const data: Record<string, number | string> = {};
  for (const [key, item] of Object.entries(value)) {
    if (typeof item === "number" || typeof item === "string") {
      data[key] = item;
    }
  }
  return data;
}

/**
 * 응답 내용에서 오류 하나를 읽습니다.
 * @param {unknown} body - 응답의 JSON
 * @returns {ApiError | null} 읽은 오류. 오류의 모양이 아니면 null
 */
export function parseApiError(body: unknown): ApiError | null {
  if (!isRecord(body) || !isRecord(body.error)) {
    return null;
  }
  const { code, detail, data } = body.error;
  if (typeof code !== "string" || typeof detail !== "string") {
    return null;
  }
  const parsedData = parseErrorData(data);
  if (parsedData === undefined) {
    return { code, detail };
  }
  return { code, detail, data: parsedData };
}
