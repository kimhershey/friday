/**
 * @file tool.test.ts
 * @description 도구 목록 읽기와, 묶음별로 모으기, 등급의 범위와 색의 계산을 확인합니다.
 * @module features/tools/lib/tool.test
 */

import { describe, expect, it } from "vitest";

import { parseTool, parseTools } from "@/features/tools/lib/toolParse";
import { gradeRange, gradeTone, groupTools } from "@/features/tools/lib/toolView";
import { TOOL_GROUPS, type BuiltinTool } from "@/features/tools/types/tool";
import { en } from "@/i18n/locales/en";
import { ko } from "@/i18n/locales/ko";

const RAW_TOOLS = [
  { name: "get_current_time", title: "시각 알아보기", group: "lookup", base_grade: 0 },
  { name: "find_files", title: "파일 찾기", group: "files", base_grade: 0 },
  { name: "delete_path", title: "파일 지우기", group: "files", base_grade: 2 },
  { name: "run_shell_command", title: "셸 명령 실행", group: "shell", base_grade: 2 },
  { name: "get_system_status", title: "PC 상태 조회", group: "lookup", base_grade: 0 },
  { name: "delete_memory", title: "기억 지우기", group: "memory", base_grade: 3 },
];

function readTools(): BuiltinTool[] {
  const tools = parseTools({ items: RAW_TOOLS });
  if (tools === null) {
    throw new Error("시험용 목록을 읽지 못했습니다");
  }
  return tools;
}

describe("도구 목록 읽기", () => {
  it("백엔드의 이름을 화면의 이름으로 옮긴다", () => {
    expect(parseTool(RAW_TOOLS[2])).toEqual({
      name: "delete_path",
      title: "파일 지우기",
      group: "files",
      baseGrade: 2,
    });
    expect(readTools()).toHaveLength(RAW_TOOLS.length);
  });

  it.each([
    ["모르는 묶음", { ...RAW_TOOLS[0], group: "payments" }],
    ["등급이 범위 밖", { ...RAW_TOOLS[0], base_grade: 5 }],
    ["등급이 정수가 아님", { ...RAW_TOOLS[0], base_grade: 1.5 }],
    ["등급이 글", { ...RAW_TOOLS[0], base_grade: "0" }],
    ["이름이 없음", { title: "시각 알아보기", group: "lookup", base_grade: 0 }],
  ])("%s이면 받지 않는다", (_label, entry) => {
    expect(parseTool(entry)).toBeNull();
    // 하나라도 틀리면 등급을 틀리게 보이지 않도록 목록 전체를 받지 않습니다.
    expect(parseTools({ items: [RAW_TOOLS[0], entry] })).toBeNull();
  });

  it("목록의 모양이 아니면 받지 않는다", () => {
    expect(parseTools(null)).toBeNull();
    expect(parseTools({ items: "없음" })).toBeNull();
    expect(parseTools({ items: [] })).toEqual([]);
  });
});

describe("묶음별로 모으기", () => {
  it("표의 순서대로 놓고, 도구가 없는 묶음은 줄을 만들지 않는다", () => {
    const rows = groupTools(readTools());

    expect(rows.map((row) => row.group)).toEqual(["lookup", "memory", "files", "shell"]);
    expect(rows[0].tools.map((tool) => tool.name)).toEqual(["get_current_time", "get_system_status"]);
  });

  it("묶음의 기본 등급은 속한 도구의 범위다", () => {
    const rows = groupTools(readTools());
    const ranges = Object.fromEntries(rows.map((row) => [row.group, gradeRange(row)]));

    expect(ranges).toEqual({ lookup: "0", memory: "3", files: "0~2", shell: "2" });
    expect(groupTools([])).toEqual([]);
  });
});

describe("등급의 색", () => {
  it("바로 수행, 2등급, 3등급, 금지를 가른다", () => {
    expect([0, 1, 2, 3, 4].map(gradeTone)).toEqual(["ok", "ok", "warn", "danger", "muted"]);
  });
});

describe("묶음의 문구", () => {
  it.each([
    ["한국어", ko],
    ["영어", en],
  ])("%s 문구에 모든 묶음의 이름과 올라가는 경우가 있다", (_label, strings) => {
    for (const group of TOOL_GROUPS) {
      expect(strings.tools.window.groups[group].name).not.toBe("");
      expect(strings.tools.window.groups[group].raises).not.toBe("");
    }
    expect(Object.keys(strings.tools.window.groups).sort()).toEqual([...TOOL_GROUPS].sort());
  });
});
