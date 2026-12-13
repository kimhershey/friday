/**
 * @file spokenTurn.test.ts
 * @description 말로 시작한 턴을 대화 판에 겹쳐 보이는 계산을 검증합니다.
 * @module features/chat/lib/spokenTurn.test
 */

import { describe, expect, it } from "vitest";

import {
  isSpokenTurnShown,
  shouldFollowSpokenTurn,
  showSpokenTurn,
  spokenTurnKey,
} from "@/features/chat/lib/spokenTurn";
import type { ChatState, SpokenTurn } from "@/features/chat/types/chat";

const IDLE_STATE: ChatState = {
  phase: "idle",
  conversationId: "c1",
  messages: [],
  pendingText: null,
  isPendingSpoken: false,
  draftAnswer: "",
  noticeCode: "turn_failed",
};

const TURN: SpokenTurn = {
  conversationId: "c1",
  turnIndex: 2,
  phase: "answering",
  userText: "지금 몇 시야?",
  answerText: "세 시예요. ",
};

describe("isSpokenTurnShown", () => {
  it("열려 있는 대화의 턴이면 겹쳐 보인다", () => {
    expect(isSpokenTurnShown(IDLE_STATE, TURN, null)).toBe(true);
    expect(isSpokenTurnShown(IDLE_STATE, { ...TURN, phase: "done" }, null)).toBe(true);
  });

  it("턴이 없거나, 기록된 메시지로 이미 바꿔 넣었으면 보이지 않는다", () => {
    expect(isSpokenTurnShown(IDLE_STATE, null, null)).toBe(false);
    expect(isSpokenTurnShown(IDLE_STATE, TURN, spokenTurnKey(TURN))).toBe(false);
  });

  it("다른 대화의 턴은 그 대화를 열기 전에는 보이지 않는다", () => {
    expect(isSpokenTurnShown({ ...IDLE_STATE, conversationId: "c2" }, TURN, null)).toBe(false);
    expect(isSpokenTurnShown({ ...IDLE_STATE, conversationId: null }, TURN, null)).toBe(false);
  });

  it("글로 묻고 답을 받는 중에는 그 턴을 가리지 않는다", () => {
    expect(isSpokenTurnShown({ ...IDLE_STATE, phase: "streaming" }, TURN, null)).toBe(false);
    expect(isSpokenTurnShown({ ...IDLE_STATE, phase: "loading" }, TURN, null)).toBe(false);
  });

  it("다음 턴은 앞선 턴을 바꿔 넣은 뒤에도 보인다", () => {
    const nextTurn = { ...TURN, turnIndex: 3 };

    expect(isSpokenTurnShown(IDLE_STATE, nextTurn, spokenTurnKey(TURN))).toBe(true);
  });
});

describe("showSpokenTurn", () => {
  it("들은 말과 나오는 답을 답하는 중인 모습으로 넣는다", () => {
    const shown = showSpokenTurn(IDLE_STATE, TURN);

    expect(shown).toEqual({
      ...IDLE_STATE,
      phase: "streaming",
      pendingText: "지금 몇 시야?",
      isPendingSpoken: true,
      draftAnswer: "세 시예요. ",
      noticeCode: null,
    });
  });
});

describe("shouldFollowSpokenTurn", () => {
  const DONE: SpokenTurn = { ...TURN, phase: "done" };

  it("끝난 턴은 기록된 메시지를 다시 읽는다", () => {
    expect(shouldFollowSpokenTurn(DONE, "c1", null)).toBe(true);
  });

  it("다른 대화의 턴이면 그 대화를 연다", () => {
    expect(shouldFollowSpokenTurn(TURN, "c2", null)).toBe(true);
  });

  it("열린 대화에서 이어지는 턴은 다시 읽지 않는다", () => {
    expect(shouldFollowSpokenTurn(TURN, "c1", null)).toBe(false);
    expect(shouldFollowSpokenTurn(null, "c1", null)).toBe(false);
  });

  it("이미 바꿔 넣은 턴은 새 대화를 시작해도 다시 열지 않는다", () => {
    expect(shouldFollowSpokenTurn(DONE, null, spokenTurnKey(DONE))).toBe(false);
  });
});
