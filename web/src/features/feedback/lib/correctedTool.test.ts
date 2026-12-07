/**
 * @file correctedTool.test.ts
 * @description 올바른 도구 호출(TR-09)을 읽고 고쳐 쓰는 칸의 값과 서로 바꾸는 계산을 확인합니다.
 * @module features/feedback/lib/correctedTool.test
 */

import { describe, expect, it } from "vitest";

import {
  TOOL_NOT_GIVEN,
  formatToolArguments,
  parseCorrectedToolCall,
  readToolCallDraft,
  takesArguments,
  toToolCallDraft,
  withToolReason,
} from "@/features/feedback/lib/correctedTool";
import { MAX_TOOL_ARGUMENTS_LENGTH, NO_TOOL_NAME } from "@/features/feedback/types/feedback";

describe("parseCorrectedToolCall", () => {
  it("이름과 넘길 값을 읽는다", () => {
    const data = { name: "web_search", arguments: { query: "날씨" } };

    expect(parseCorrectedToolCall(data)).toEqual({
      name: "web_search",
      arguments: { query: "날씨" },
    });
  });

  it("넘길 값이 없거나 객체가 아니면 빈 값으로 읽는다", () => {
    expect(parseCorrectedToolCall({ name: "none" })).toEqual({ name: "none", arguments: {} });
    expect(parseCorrectedToolCall({ name: "a", arguments: [1] })).toEqual({
      name: "a",
      arguments: {},
    });
  });

  it("남기지 않았거나 이름이 없으면 null이다", () => {
    expect(parseCorrectedToolCall(null)).toBeNull();
    expect(parseCorrectedToolCall(undefined)).toBeNull();
    expect(parseCorrectedToolCall({ name: "" })).toBeNull();
    expect(parseCorrectedToolCall({ arguments: {} })).toBeNull();
  });
});

describe("toToolCallDraft", () => {
  it("남긴 것이 없으면 적지 않음으로 시작한다", () => {
    expect(toToolCallDraft(null)).toEqual({ name: TOOL_NOT_GIVEN, argumentsText: "" });
  });

  it("남긴 값을 칸의 글로 바꾼다", () => {
    const toolCall = { name: "web_search", arguments: { query: "날씨" } };

    expect(toToolCallDraft(toolCall)).toEqual({
      name: "web_search",
      argumentsText: '{"query":"날씨"}',
    });
    expect(formatToolArguments({ name: "web_search", arguments: {} })).toBe("");
  });
});

describe("readToolCallDraft", () => {
  it("적지 않았으면 null을 남긴다", () => {
    expect(readToolCallDraft({ name: TOOL_NOT_GIVEN, argumentsText: "{나쁜 글" })).toEqual({
      isValid: true,
      toolCall: null,
    });
  });

  it("도구를 쓰지 않았어야 하면 넘길 값을 버린다", () => {
    expect(readToolCallDraft({ name: NO_TOOL_NAME, argumentsText: '{"a":1}' })).toEqual({
      isValid: true,
      toolCall: { name: NO_TOOL_NAME, arguments: {} },
    });
  });

  it("넘길 값은 비워 두거나 JSON 객체로 적는다", () => {
    expect(readToolCallDraft({ name: "web_search", argumentsText: "  " })).toEqual({
      isValid: true,
      toolCall: { name: "web_search", arguments: {} },
    });
    expect(readToolCallDraft({ name: "web_search", argumentsText: ' {"query": "날씨"} ' })).toEqual(
      {
        isValid: true,
        toolCall: { name: "web_search", arguments: { query: "날씨" } },
      },
    );
  });

  it.each(["{나쁜 글", "[1, 2]", '"글"', "3", "null"])(
    "객체가 아닌 값 %s 는 받지 않는다",
    (text) => {
      expect(readToolCallDraft({ name: "web_search", argumentsText: text })).toEqual({
        isValid: false,
      });
    },
  );

  it("너무 긴 값은 받지 않는다", () => {
    const long = JSON.stringify({ query: "가".repeat(MAX_TOOL_ARGUMENTS_LENGTH) });

    expect(readToolCallDraft({ name: "web_search", argumentsText: long })).toEqual({
      isValid: false,
    });
  });
});

describe("takesArguments", () => {
  it("실제 도구를 골랐을 때만 넘길 값을 적는다", () => {
    expect(takesArguments(TOOL_NOT_GIVEN)).toBe(false);
    expect(takesArguments(NO_TOOL_NAME)).toBe(false);
    expect(takesArguments("web_search")).toBe(true);
  });
});

describe("withToolReason", () => {
  const toolCall = { name: "web_search", arguments: {} };

  it("올바른 도구 호출을 남기면 도구를 잘못 썼다는 이유를 붙인다", () => {
    expect(withToolReason(["wrong_fact"], toolCall)).toEqual(["wrong_fact", "wrong_tool"]);
  });

  it("남기지 않거나 이미 붙어 있으면 그대로 둔다", () => {
    expect(withToolReason(["wrong_fact"], null)).toEqual(["wrong_fact"]);
    expect(withToolReason(["wrong_tool"], toolCall)).toEqual(["wrong_tool"]);
  });

  it("더 붙일 자리가 없으면 그대로 둔다", () => {
    const full = ["wrong_fact", "off_topic", "too_long", "awkward", "other"] as const;

    expect(withToolReason(full, toolCall)).toEqual([...full]);
  });
});
