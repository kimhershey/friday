/**
 * @file escapeKey.ts
 * @description 떠 있는 창이 열려 있을 때 Esc를 누르면 무엇을 할지 정합니다.
 * @module common/lib/escapeKey
 *
 * 글을 적던 칸에서 누른 Esc로 창이 바로 닫혀 적던 것을 잃지 않도록, 창 안의 입력 칸에서는 먼저 칸을 떠나고
 * 한 번 더 누르면 닫습니다.
 */

/** Esc를 누른 자리. DOM 요소에서 필요한 것만 옮겨 적습니다. */
export type EscapeTarget = {
  /** 요소의 이름(대문자). 예: "INPUT" */
  tagName: string;
  /** input 요소의 type. input이 아니면 null */
  inputType: string | null;
  /** 글을 고칠 수 있는 요소(contenteditable)인지 */
  isContentEditable: boolean;
  /** 열려 있는 창 안의 요소인지 */
  isInsideWindow: boolean;
};

/** Esc로 할 일: 아무것도 하지 않음, 입력 칸을 떠나 창으로 포커스를 옮김, 창을 닫음. */
export type EscapeAction = "ignore" | "leave_field" | "close";

/** 글자를 적지 않는 input의 type. 이런 칸에서는 Esc로 잃을 글이 없습니다. */
const NON_TEXT_INPUT_TYPES: ReadonlySet<string> = new Set([
  "button",
  "checkbox",
  "color",
  "file",
  "image",
  "radio",
  "range",
  "reset",
  "submit",
]);

/**
 * 글을 적는 칸인지 봅니다.
 * @param {Pick<EscapeTarget, "tagName" | "inputType" | "isContentEditable">} target - 살펴볼 자리
 * @returns {boolean} 글상자, 글을 적는 input, 고칠 수 있는 요소면 true
 */
export function isTextField(
  target: Pick<EscapeTarget, "tagName" | "inputType" | "isContentEditable">,
): boolean {
  if (target.isContentEditable || target.tagName === "TEXTAREA") {
    return true;
  }
  if (target.tagName !== "INPUT") {
    return false;
  }
  return !NON_TEXT_INPUT_TYPES.has(target.inputType ?? "text");
}

/**
 * Esc를 누른 자리에 따라 할 일을 고릅니다.
 * @param {EscapeTarget} target - Esc를 누른 자리
 * @returns {EscapeAction} 할 일
 */
export function chooseEscapeAction(target: EscapeTarget): EscapeAction {
  // 고르기 칸의 Esc는 펼친 목록을 접는 데 쓰입니다.
  if (target.tagName === "SELECT") {
    return "ignore";
  }
  if (!isTextField(target)) {
    return "close";
  }
  // 창 밖의 입력 칸(대화 판)에서 글을 적는 중이면 창을 건드리지 않습니다.
  if (!target.isInsideWindow) {
    return "ignore";
  }
  return "leave_field";
}
