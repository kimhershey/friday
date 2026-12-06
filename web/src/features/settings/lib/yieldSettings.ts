/**
 * @file yieldSettings.ts
 * @description GPU를 양보하는 규칙을 읽고, 더할 프로그램의 이름을 다듬고 견줍니다.
 * @module features/settings/lib/yieldSettings
 */

import {
  YIELD_METHODS,
  type ProgramDraftProblem,
  type YieldMethod,
  type YieldSettings,
} from "@/features/settings/types/yieldSettings";

/** 실행 파일의 이름에 쓸 수 없는 글자. 백엔드(shared/domain/yield_policy.py)와 같습니다. */
const FORBIDDEN_CHARACTERS = /[<>:"|?*\u0000-\u001f]/;
const EXECUTABLE_SUFFIX = ".exe";
const MAX_PROGRAM_NAME_LENGTH = 100;
/** 한 번에 보낼 수 있는 목록의 길이. 백엔드의 한도와 같습니다. */
const MAX_PROGRAMS_IN_REQUEST = 30;

/**
 * 값이 글의 목록인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 글만 든 목록이면 true
 */
function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

/**
 * 값이 양보하는 방식인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 방식이면 true
 */
function isYieldMethod(value: unknown): value is YieldMethod {
  return YIELD_METHODS.some((method) => method === value);
}

/**
 * 백엔드가 준 양보하는 규칙을 읽습니다.
 * @param {unknown} data - 규칙의 JSON
 * @returns {YieldSettings | null} 읽은 규칙. 모양이 다르면 null
 */
export function parseYieldSettings(data: unknown): YieldSettings | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const maxPrograms = record.max_programs;
  if (!isYieldMethod(record.method) || !isStringList(record.programs)) {
    return null;
  }
  if (typeof maxPrograms !== "number" || !Number.isInteger(maxPrograms)) {
    return null;
  }
  return { method: record.method, programs: record.programs, maxPrograms };
}

/**
 * 백엔드가 준, 고를 만한 프로그램의 목록을 읽습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {string[] | null} 실행 파일의 이름들. 모양이 다르면 null
 */
export function parseYieldCandidates(data: unknown): string[] | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const programs = (data as Record<string, unknown>).programs;
  return isStringList(programs) ? programs : null;
}

/**
 * 적은 글을 실행 파일의 이름으로 다듬습니다. 경로를 적었으면 끝의 이름만 남깁니다.
 * @param {string} text - 적은 글
 * @returns {string} 다듬은 이름. 남는 것이 없으면 빈 글
 */
export function tidyProgramName(text: string): string {
  const unquoted = text
    .trim()
    .replace(/^"+|"+$/g, "")
    .trim();
  const parts = unquoted.split(/[\\/]/);
  return (parts[parts.length - 1] ?? "").trim();
}

/**
 * 두 이름이 같은 프로그램인지 견줄 때 쓰는 열쇠를 만듭니다. 대소문자와 끝의 `.exe`는 가리지 않습니다.
 * @param {string} name - 실행 파일의 이름
 * @returns {string} 견줄 때 쓰는 열쇠
 */
export function programKey(name: string): string {
  const key = name.trim().toLowerCase();
  return key.endsWith(EXECUTABLE_SUFFIX) ? key.slice(0, -EXECUTABLE_SUFFIX.length) : key;
}

/**
 * 더하려고 적은 프로그램에서 틀린 곳을 찾습니다. 백엔드가 다시 확인합니다.
 * @param {string} text - 적은 글
 * @param {YieldSettings} settings - 지금의 규칙
 * @returns {ProgramDraftProblem | null} 틀린 곳. 없으면 null
 */
export function findProgramProblem(
  text: string,
  settings: YieldSettings,
): ProgramDraftProblem | null {
  if (text.trim() === "") {
    return "empty";
  }
  const name = tidyProgramName(text);
  const key = programKey(name);
  const isTooLong = name.length > MAX_PROGRAM_NAME_LENGTH;
  if (key === "" || isTooLong || FORBIDDEN_CHARACTERS.test(name)) {
    return "shape";
  }
  if (settings.programs.some((program) => programKey(program) === key)) {
    return "duplicate";
  }
  if (settings.programs.length >= settings.maxPrograms) {
    return "full";
  }
  return null;
}

/**
 * 프로그램 하나를 더한 목록을 만듭니다.
 * @param {YieldSettings} settings - 지금의 규칙
 * @param {string} text - 더할 프로그램
 * @returns {string[]} 더한 뒤의 목록
 */
export function withProgram(settings: YieldSettings, text: string): string[] {
  return [...settings.programs, tidyProgramName(text)];
}

/**
 * 프로그램 하나를 뺀 목록을 만듭니다.
 * @param {YieldSettings} settings - 지금의 규칙
 * @param {string} program - 뺄 프로그램
 * @returns {string[]} 뺀 뒤의 목록
 */
export function withoutProgram(settings: YieldSettings, program: string): string[] {
  return settings.programs.filter((item) => item !== program);
}

/**
 * 고를 만한 프로그램에서 이미 목록에 있는 것을 뺍니다.
 * @param {string[]} candidates - 켜져 있는 프로그램의 이름들
 * @param {YieldSettings} settings - 지금의 규칙
 * @returns {string[]} 아직 목록에 없는 이름들
 */
export function unlistedCandidates(candidates: string[], settings: YieldSettings): string[] {
  const listed = new Set(settings.programs.map(programKey));
  return candidates.filter((candidate) => !listed.has(programKey(candidate)));
}

/**
 * 양보하는 규칙을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 모양이 다른 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizeYieldPatch(body: Record<string, unknown>): Record<string, unknown> | null {
  const patch: Record<string, unknown> = {};
  for (const [name, value] of Object.entries(body)) {
    if (name === "method" && isYieldMethod(value)) {
      patch.method = value;
      continue;
    }
    if (name === "programs" && isStringList(value) && value.length <= MAX_PROGRAMS_IN_REQUEST) {
      patch.programs = value;
      continue;
    }
    return null;
  }
  return Object.keys(patch).length === 0 ? null : patch;
}
