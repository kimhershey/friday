/**
 * @file tool.ts
 * @description 도구 창(FW-06)이 보이는 내장 도구와 그 묶음의 모양입니다. 묶음의 이름은 백엔드와 같습니다.
 * @module features/tools/types/tool
 */

/** 도구의 묶음. 놓인 순서가 표의 순서입니다. */
export const TOOL_GROUPS = [
  "lookup",
  "memory",
  "feedback",
  "display",
  "web",
  "apps",
  "files",
  "system_settings",
  "schedules",
  "procedures",
  "power",
  "shell",
  "browser",
  "screen",
] as const;

export type ToolGroupId = (typeof TOOL_GROUPS)[number];

/** 등록된 내장 도구 하나. */
export type BuiltinTool = {
  /** 모델이 부르는 이름 */
  name: string;
  /** 화면과 활동 기록에 보이는 이름 */
  title: string;
  /** 도구의 묶음 */
  group: ToolGroupId;
  /** 기본 등급(0~4). 인자에 따라 올라가기만 합니다. */
  baseGrade: number;
};

/** 표의 한 줄: 묶음 하나와 거기에 속한 도구들. */
export type ToolGroupRow = {
  group: ToolGroupId;
  /** 속한 도구의 기본 등급 가운데 가장 낮은 것과 높은 것 */
  minGrade: number;
  maxGrade: number;
  /** 속한 도구(등록한 순서대로) */
  tools: BuiltinTool[];
};

/** 등급의 숫자에 입히는 색의 종류. */
export type GradeTone = "ok" | "warn" | "danger" | "muted";
