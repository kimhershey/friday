/**
 * @file permissionSettings.ts
 * @description 권한 설정을 읽고, 화면에 보일 값과 더할 주소를 계산합니다.
 * @module features/settings/lib/permissionSettings
 */

import {
  MAX_INTERNAL_HOSTS,
  type HostDraftProblem,
  type PermissionSettings,
} from "@/features/settings/types/permissionSettings";

/** 주소에 붙으면 안 되는 것: 빈칸, 경로, 대괄호, `http://` 같은 앞머리. */
const NOT_A_HOST = /[\s/[\]@?#]|:\/\//;
/** 이름 뒤에 붙은 포트(예: router.home:8080). IPv6 주소는 쌍점이 둘 이상입니다. */
const NAME_WITH_PORT = /^[^:]+:\d+$/;

/**
 * 값이 글의 목록인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 글만 든 목록이면 true
 */
function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

/**
 * 값이 정수의 목록인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정수만 든 목록이면 true
 */
function isIntegerList(value: unknown): value is number[] {
  return Array.isArray(value) && value.every((item) => Number.isInteger(item));
}

/**
 * 백엔드가 준 권한 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {PermissionSettings | null} 읽은 설정. 모양이 다르면 null
 */
export function parsePermissionSettings(data: unknown): PermissionSettings | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const waitSeconds = record.approval_wait_seconds;
  const waitChoices = record.approval_wait_choices;
  const fixedHosts = record.fixed_internal_hosts;
  const hosts = record.internal_hosts;

  const isWaitValid = typeof waitSeconds === "number" && Number.isInteger(waitSeconds);
  if (!isWaitValid || !isIntegerList(waitChoices)) {
    return null;
  }
  if (!isStringList(fixedHosts) || !isStringList(hosts)) {
    return null;
  }
  return {
    approvalWaitSeconds: waitSeconds,
    approvalWaitChoices: waitChoices,
    fixedInternalHosts: fixedHosts,
    internalHosts: hosts,
  };
}

/**
 * 고르는 칸에 보일 기다리는 시간을 작은 것부터 늘어놓습니다. 지금 값이 고를 수 있는 값이 아니어도(환경변수로 정한 값) 함께 보입니다.
 * @param {PermissionSettings} settings - 권한 설정
 * @returns {number[]} 보일 시간(초)
 */
export function waitOptions(settings: PermissionSettings): number[] {
  const all = new Set([...settings.approvalWaitChoices, settings.approvalWaitSeconds]);
  return [...all].sort((a, b) => a - b);
}

/**
 * 더하려고 적은 주소에서 틀린 곳을 찾습니다. 이름의 자세한 모양은 백엔드가 다시 확인합니다.
 * @param {string} text - 적은 글
 * @param {PermissionSettings} settings - 지금의 권한 설정
 * @returns {HostDraftProblem | null} 틀린 곳. 없으면 null
 */
export function findHostProblem(
  text: string,
  settings: PermissionSettings,
): HostDraftProblem | null {
  const host = text.trim().toLowerCase();
  if (host === "") {
    return "empty";
  }
  if (NOT_A_HOST.test(host) || NAME_WITH_PORT.test(host)) {
    return "shape";
  }
  const isKnown = settings.internalHosts.includes(host) || settings.fixedInternalHosts.includes(host);
  if (isKnown) {
    return "duplicate";
  }
  if (settings.internalHosts.length >= MAX_INTERNAL_HOSTS) {
    return "full";
  }
  return null;
}

/**
 * 주소 하나를 더한 목록을 만듭니다.
 * @param {PermissionSettings} settings - 지금의 권한 설정
 * @param {string} text - 더할 주소
 * @returns {string[]} 더한 뒤의 목록
 */
export function withHost(settings: PermissionSettings, text: string): string[] {
  return [...settings.internalHosts, text.trim().toLowerCase()];
}

/**
 * 주소 하나를 뺀 목록을 만듭니다.
 * @param {PermissionSettings} settings - 지금의 권한 설정
 * @param {string} host - 뺄 주소
 * @returns {string[]} 뺀 뒤의 목록
 */
export function withoutHost(settings: PermissionSettings, host: string): string[] {
  return settings.internalHosts.filter((item) => item !== host);
}

/**
 * 권한 설정을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 모양이 다른 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizePermissionPatch(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const patch: Record<string, unknown> = {};
  for (const [name, value] of Object.entries(body)) {
    if (name === "approval_wait_seconds" && typeof value === "number" && Number.isInteger(value)) {
      patch.approval_wait_seconds = value;
      continue;
    }
    if (name === "internal_hosts" && isStringList(value) && value.length <= MAX_INTERNAL_HOSTS) {
      patch.internal_hosts = value;
      continue;
    }
    return null;
  }
  return Object.keys(patch).length === 0 ? null : patch;
}
