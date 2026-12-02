/**
 * @file toolParse.ts
 * @description 웹 서버가 준 도구 목록의 JSON을 확인해 화면에서 쓰는 모양으로 읽습니다.
 * @module features/tools/lib/toolParse
 */

import { isRecord } from "@/common/lib/apiError";
import { TOOL_GROUPS, type BuiltinTool, type ToolGroupId } from "@/features/tools/types/tool";

const MIN_GRADE = 0;
const MAX_GRADE = 4;

function isToolGroup(value: unknown): value is ToolGroupId {
  return typeof value === "string" && (TOOL_GROUPS as readonly string[]).includes(value);
}

function isGrade(value: unknown): value is number {
  return (
    typeof value === "number" && Number.isInteger(value) && value >= MIN_GRADE && value <= MAX_GRADE
  );
}

/**
 * 도구 하나를 읽습니다.
 * @param {unknown} data - 도구 하나의 JSON
 * @returns {BuiltinTool | null} 읽은 도구. 모양이 다르면 null
 */
export function parseTool(data: unknown): BuiltinTool | null {
  if (!isRecord(data)) {
    return null;
  }
  const { name, title, group, base_grade: baseGrade } = data;
  if (typeof name !== "string" || typeof title !== "string") {
    return null;
  }
  if (!isToolGroup(group) || !isGrade(baseGrade)) {
    return null;
  }
  return { name, title, group, baseGrade };
}

/**
 * 도구의 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다(등급을 틀리게 보이지 않기 위해).
 * @param {unknown} data - 목록의 JSON
 * @returns {BuiltinTool[] | null} 읽은 목록(등록한 순서대로). 모양이 다르면 null
 */
export function parseTools(data: unknown): BuiltinTool[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const tools: BuiltinTool[] = [];
  for (const entry of data.items) {
    const tool = parseTool(entry);
    if (tool === null) {
      return null;
    }
    tools.push(tool);
  }
  return tools;
}
