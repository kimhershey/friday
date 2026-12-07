/**
 * @file correctedTool.ts
 * @description 고친 답과 함께 남기는 올바른 도구 호출(TR-09)을 읽고, 고쳐 쓰는 칸의 값과 서로 바꾸는 계산입니다.
 * @module features/feedback/lib/correctedTool
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MAX_REASON_TAGS,
  MAX_TOOL_ARGUMENTS_LENGTH,
  NO_TOOL_NAME,
  type CorrectedToolCall,
  type ReasonTag,
} from "@/features/feedback/types/feedback";

/** 고르는 칸에서 "적지 않음"을 뜻하는 값. */
export const TOOL_NOT_GIVEN = "";

/** 올바른 도구 호출과 함께 붙이는 이유. */
const TOOL_REASON: ReasonTag = "wrong_tool";

/** 고쳐 쓰는 칸에 적는 중인 올바른 도구 호출. */
export type ToolCallDraft = {
  /** 고른 도구의 이름. 적지 않으면 TOOL_NOT_GIVEN, 쓰지 않았어야 하면 NO_TOOL_NAME */
  name: string;
  /** 넘겼어야 하는 값을 적은 JSON 글 */
  argumentsText: string;
};

/** 적는 중인 값을 읽은 결과. 값의 모양이 틀리면 isValid가 false입니다. */
export type ToolCallReading =
  | { isValid: true; toolCall: CorrectedToolCall | null }
  | { isValid: false };

/**
 * 웹 서버가 준 올바른 도구 호출을 읽습니다.
 * @param {unknown} data - 올바른 도구 호출의 JSON
 * @returns {CorrectedToolCall | null} 읽은 값. 없거나 모양이 다르면 null
 */
export function parseCorrectedToolCall(data: unknown): CorrectedToolCall | null {
  if (!isRecord(data) || typeof data.name !== "string" || data.name === "") {
    return null;
  }
  const given: unknown = data.arguments;
  const hasArguments = isRecord(given) && !Array.isArray(given);
  return { name: data.name, arguments: hasArguments ? given : {} };
}

/**
 * 넘겼어야 하는 값을 한 줄의 글로 바꿉니다.
 * @param {CorrectedToolCall} toolCall - 올바른 도구 호출
 * @returns {string} JSON 글. 값이 없으면 빈 글
 */
export function formatToolArguments(toolCall: CorrectedToolCall): string {
  if (Object.keys(toolCall.arguments).length === 0) {
    return "";
  }
  return JSON.stringify(toolCall.arguments);
}

/**
 * 남아 있는 올바른 도구 호출을 고쳐 쓰는 칸의 값으로 바꿉니다.
 * @param {CorrectedToolCall | null} toolCall - 남아 있는 값. 없으면 null
 * @returns {ToolCallDraft} 칸에 처음 채울 값
 */
export function toToolCallDraft(toolCall: CorrectedToolCall | null): ToolCallDraft {
  if (toolCall === null) {
    return { name: TOOL_NOT_GIVEN, argumentsText: "" };
  }
  return { name: toolCall.name, argumentsText: formatToolArguments(toolCall) };
}

/**
 * 고른 것이 넘길 값을 적을 수 있는 도구인지 봅니다.
 * @param {string} name - 고른 이름
 * @returns {boolean} 실제 도구를 골랐으면 true
 */
export function takesArguments(name: string): boolean {
  return name !== TOOL_NOT_GIVEN && name !== NO_TOOL_NAME;
}

/**
 * 고쳐 쓰는 칸에 적은 값을 올바른 도구 호출로 읽습니다.
 * @param {ToolCallDraft} draft - 적는 중인 값
 * @returns {ToolCallReading} 읽은 값(적지 않았으면 null). 넘길 값이 JSON 객체가 아니거나 너무 길면 isValid가 false
 */
export function readToolCallDraft(draft: ToolCallDraft): ToolCallReading {
  // 1) 적지 않았거나 도구를 쓰지 않았어야 하는 경우에는 넘길 값이 없습니다.
  if (draft.name === TOOL_NOT_GIVEN) {
    return { isValid: true, toolCall: null };
  }
  if (draft.name === NO_TOOL_NAME) {
    return { isValid: true, toolCall: { name: NO_TOOL_NAME, arguments: {} } };
  }

  // 2) 넘길 값은 비워 두거나 JSON 객체로 적습니다.
  const text = draft.argumentsText.trim();
  if (text === "") {
    return { isValid: true, toolCall: { name: draft.name, arguments: {} } };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { isValid: false };
  }
  if (!isRecord(parsed) || Array.isArray(parsed)) {
    return { isValid: false };
  }
  if (JSON.stringify(parsed).length > MAX_TOOL_ARGUMENTS_LENGTH) {
    return { isValid: false };
  }
  return { isValid: true, toolCall: { name: draft.name, arguments: parsed } };
}

/**
 * 올바른 도구 호출을 남길 때 "도구를 잘못 씀"이라는 이유를 함께 붙입니다.
 * @param {readonly ReasonTag[]} reasonTags - 지금의 이유
 * @param {CorrectedToolCall | null} toolCall - 올바른 도구 호출. 남기지 않으면 null
 * @returns {ReasonTag[]} 남길 이유. 이미 붙어 있거나 더 붙일 자리가 없으면 그대로입니다.
 */
export function withToolReason(
  reasonTags: readonly ReasonTag[],
  toolCall: CorrectedToolCall | null,
): ReasonTag[] {
  const isAlreadyTagged = reasonTags.includes(TOOL_REASON);
  const hasRoom = reasonTags.length < MAX_REASON_TAGS;
  if (toolCall === null || isAlreadyTagged || !hasRoom) {
    return [...reasonTags];
  }
  return [...reasonTags, TOOL_REASON];
}
