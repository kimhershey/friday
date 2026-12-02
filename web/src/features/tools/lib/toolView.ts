/**
 * @file toolView.ts
 * @description 도구 창에 보일 값의 계산 — 도구를 묶음별로 모으고, 등급의 범위와 색을 정합니다.
 * @module features/tools/lib/toolView
 */

import {
  TOOL_GROUPS,
  type BuiltinTool,
  type GradeTone,
  type ToolGroupRow,
} from "@/features/tools/types/tool";

/** 승인을 받는 등급과 금지 등급. */
const GRADE_REVERSIBLE = 2;
const GRADE_IRREVERSIBLE = 3;
const GRADE_FORBIDDEN = 4;

/**
 * 도구를 묶음별로 모읍니다. 도구가 없는 묶음은 줄을 만들지 않습니다.
 * @param {BuiltinTool[]} tools - 등록된 도구(등록한 순서대로)
 * @returns {ToolGroupRow[]} 묶음의 줄(표에 놓는 순서대로)
 */
export function groupTools(tools: BuiltinTool[]): ToolGroupRow[] {
  const rows: ToolGroupRow[] = [];
  for (const group of TOOL_GROUPS) {
    const members = tools.filter((tool) => tool.group === group);
    if (members.length === 0) {
      continue;
    }
    const grades = members.map((tool) => tool.baseGrade);
    rows.push({
      group,
      minGrade: Math.min(...grades),
      maxGrade: Math.max(...grades),
      tools: members,
    });
  }
  return rows;
}

/**
 * 묶음의 기본 등급을 적습니다. 도구마다 다르면 범위로 적습니다.
 * @param {ToolGroupRow} row - 묶음의 줄
 * @returns {string} "1"이나 "0~2" 같은 글
 */
export function gradeRange(row: ToolGroupRow): string {
  if (row.minGrade === row.maxGrade) {
    return String(row.minGrade);
  }
  return `${row.minGrade}~${row.maxGrade}`;
}

/**
 * 등급의 숫자에 입힐 색의 종류를 정합니다. 승인과 권한 창의 등급 표와 같은 색입니다.
 * @param {number} grade - 등급(0~4)
 * @returns {GradeTone} 바로 수행은 ok, 2등급은 warn, 3등급은 danger, 금지는 muted
 */
export function gradeTone(grade: number): GradeTone {
  if (grade >= GRADE_FORBIDDEN) {
    return "muted";
  }
  if (grade === GRADE_IRREVERSIBLE) {
    return "danger";
  }
  if (grade === GRADE_REVERSIBLE) {
    return "warn";
  }
  return "ok";
}
