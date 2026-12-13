/**
 * @file escapeKey.test.ts
 * @description 떠 있는 창의 Esc 규칙을 확인합니다.
 * @module common/lib/escapeKey.test
 */

import { describe, expect, it } from "vitest";

import { chooseEscapeAction, isTextField, type EscapeTarget } from "@/common/lib/escapeKey";

/**
 * 시험에 쓸 자리를 만듭니다.
 * @param {Partial<EscapeTarget>} overrides - 바꿀 값
 * @returns {EscapeTarget} Esc를 누른 자리
 */
function targetOf(overrides: Partial<EscapeTarget>): EscapeTarget {
  return {
    tagName: "BUTTON",
    inputType: null,
    isContentEditable: false,
    isInsideWindow: true,
    ...overrides,
  };
}

describe("isTextField", () => {
  it("글상자와 글을 적는 input을 입력 칸으로 본다", () => {
    expect(isTextField(targetOf({ tagName: "TEXTAREA" }))).toBe(true);
    expect(isTextField(targetOf({ tagName: "INPUT", inputType: "text" }))).toBe(true);
    expect(isTextField(targetOf({ tagName: "INPUT", inputType: "time" }))).toBe(true);
    expect(isTextField(targetOf({ tagName: "DIV", isContentEditable: true }))).toBe(true);
  });

  it("체크 칸과 미는 칸, 단추는 입력 칸으로 보지 않는다", () => {
    expect(isTextField(targetOf({ tagName: "INPUT", inputType: "checkbox" }))).toBe(false);
    expect(isTextField(targetOf({ tagName: "INPUT", inputType: "range" }))).toBe(false);
    expect(isTextField(targetOf({ tagName: "BUTTON" }))).toBe(false);
  });
});

describe("chooseEscapeAction", () => {
  it("단추나 창의 바탕에서 누르면 창을 닫는다", () => {
    expect(chooseEscapeAction(targetOf({ tagName: "BUTTON" }))).toBe("close");
    expect(chooseEscapeAction(targetOf({ tagName: "SECTION" }))).toBe("close");
    expect(chooseEscapeAction(targetOf({ tagName: "BODY", isInsideWindow: false }))).toBe("close");
  });

  it("창 안의 입력 칸에서는 먼저 칸을 떠난다", () => {
    expect(chooseEscapeAction(targetOf({ tagName: "INPUT", inputType: "text" }))).toBe(
      "leave_field",
    );
    expect(chooseEscapeAction(targetOf({ tagName: "TEXTAREA" }))).toBe("leave_field");
  });

  it("창 밖의 입력 칸과 고르기 칸에서는 아무것도 하지 않는다", () => {
    const chatInput = targetOf({ tagName: "TEXTAREA", isInsideWindow: false });
    expect(chooseEscapeAction(chatInput)).toBe("ignore");
    expect(chooseEscapeAction(targetOf({ tagName: "SELECT" }))).toBe("ignore");
  });
});
