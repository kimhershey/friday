/**
 * @file yieldSettings.test.ts
 * @description GPU를 양보하는 규칙을 읽고, 더할 프로그램의 이름을 다듬고 견주는 것을 확인합니다.
 * @module features/settings/lib/yieldSettings.test
 */

import { describe, expect, it } from "vitest";

import {
  findProgramProblem,
  parseYieldCandidates,
  parseYieldSettings,
  programKey,
  sanitizeYieldPatch,
  tidyProgramName,
  unlistedCandidates,
  withProgram,
  withoutProgram,
} from "@/features/settings/lib/yieldSettings";
import type { YieldSettings } from "@/features/settings/types/yieldSettings";

const JSON_SETTINGS = {
  method: "small_model",
  methods: ["small_model", "unload"],
  programs: ["game.exe"],
  max_programs: 30,
};

const SETTINGS: YieldSettings = { method: "small_model", programs: ["game.exe"], maxPrograms: 30 };

describe("parseYieldSettings", () => {
  it("백엔드가 준 규칙을 읽는다", () => {
    expect(parseYieldSettings(JSON_SETTINGS)).toEqual(SETTINGS);
  });

  it("모양이 다르면 읽지 않는다", () => {
    expect(parseYieldSettings(null)).toBeNull();
    expect(parseYieldSettings({ ...JSON_SETTINGS, method: "sideways" })).toBeNull();
    expect(parseYieldSettings({ ...JSON_SETTINGS, programs: [1] })).toBeNull();
    expect(parseYieldSettings({ ...JSON_SETTINGS, max_programs: "30" })).toBeNull();
  });
});

describe("parseYieldCandidates", () => {
  it("고를 만한 프로그램의 이름을 읽는다", () => {
    expect(parseYieldCandidates({ programs: ["game.exe", "chrome.exe"] })).toEqual([
      "game.exe",
      "chrome.exe",
    ]);
    expect(parseYieldCandidates({ programs: [] })).toEqual([]);
  });

  it("모양이 다르면 읽지 않는다", () => {
    expect(parseYieldCandidates({ programs: "game.exe" })).toBeNull();
    expect(parseYieldCandidates([])).toBeNull();
  });
});

describe("tidyProgramName", () => {
  it("둘레의 빈칸과 따옴표를 떼고 경로는 끝의 이름만 남긴다", () => {
    expect(tidyProgramName("  game.exe ")).toBe("game.exe");
    expect(tidyProgramName('"C:\\Program Files\\Studio\\Editor.exe"')).toBe("Editor.exe");
    expect(tidyProgramName("/usr/bin/blender")).toBe("blender");
    expect(tidyProgramName("C:\\Games\\")).toBe("");
  });
});

describe("programKey", () => {
  it("대소문자와 끝의 .exe를 가리지 않는다", () => {
    expect(programKey("Game.EXE")).toBe(programKey("game"));
    expect(programKey("game.exe")).not.toBe(programKey("game2.exe"));
  });
});

describe("findProgramProblem", () => {
  it("더할 수 있는 이름은 통과시킨다", () => {
    expect(findProgramProblem("editor.exe", SETTINGS)).toBeNull();
    expect(findProgramProblem("C:\\Studio\\Editor.exe", SETTINGS)).toBeNull();
  });

  it("빈 글, 이름이 아닌 글, 이미 있는 프로그램을 가려낸다", () => {
    expect(findProgramProblem("   ", SETTINGS)).toBe("empty");
    expect(findProgramProblem("what?.exe", SETTINGS)).toBe("shape");
    expect(findProgramProblem(".exe", SETTINGS)).toBe("shape");
    expect(findProgramProblem("a".repeat(101), SETTINGS)).toBe("shape");
    expect(findProgramProblem("GAME", SETTINGS)).toBe("duplicate");
  });

  it("한도까지 찼으면 더 받지 않는다", () => {
    const full: YieldSettings = { ...SETTINGS, maxPrograms: 1 };

    expect(findProgramProblem("editor.exe", full)).toBe("full");
  });
});

describe("withProgram, withoutProgram", () => {
  it("다듬은 이름을 끝에 더한다", () => {
    expect(withProgram(SETTINGS, " C:\\Studio\\Editor.exe ")).toEqual(["game.exe", "Editor.exe"]);
  });

  it("고른 프로그램만 뺀다", () => {
    const settings: YieldSettings = { ...SETTINGS, programs: ["game.exe", "editor.exe"] };

    expect(withoutProgram(settings, "game.exe")).toEqual(["editor.exe"]);
  });
});

describe("unlistedCandidates", () => {
  it("이미 목록에 있는 프로그램은 뺀다", () => {
    expect(unlistedCandidates(["Game.exe", "chrome.exe"], SETTINGS)).toEqual(["chrome.exe"]);
  });
});

describe("sanitizeYieldPatch", () => {
  it("아는 항목만 넘긴다", () => {
    expect(sanitizeYieldPatch({ method: "unload" })).toEqual({ method: "unload" });
    expect(sanitizeYieldPatch({ programs: ["game.exe"] })).toEqual({ programs: ["game.exe"] });
    expect(sanitizeYieldPatch({ programs: [] })).toEqual({ programs: [] });
  });

  it("모르는 항목, 모양이 다른 값, 빈 요청은 받지 않는다", () => {
    expect(sanitizeYieldPatch({})).toBeNull();
    expect(sanitizeYieldPatch({ method: "sideways" })).toBeNull();
    expect(sanitizeYieldPatch({ programs: "game.exe" })).toBeNull();
    expect(sanitizeYieldPatch({ programs: Array.from({ length: 31 }, () => "a.exe") })).toBeNull();
    expect(sanitizeYieldPatch({ method: "unload", mode: "yield" })).toBeNull();
  });
});
