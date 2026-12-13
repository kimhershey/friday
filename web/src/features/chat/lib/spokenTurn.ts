/**
 * @file spokenTurn.ts
 * @description 말로 시작한 턴을 대화 판의 상태에 겹쳐 보이는 계산입니다.
 * @module features/chat/lib/spokenTurn
 *
 * 말로 시작한 턴은 이 화면이 보낸 것이 아니라서, 음성 상태 스트림이 알려 주는 모습을
 * 글로 보낸 턴과 같은 자리에 그립니다. 턴이 끝나면 기록된 메시지를 다시 읽어 바꿔 넣습니다.
 */

import type { ChatState, SpokenTurn } from "@/features/chat/types/chat";

/**
 * 말로 시작한 턴을 가리키는 값을 만듭니다. 같은 턴의 사건은 같은 값을 냅니다.
 * @param {SpokenTurn} turn - 말로 시작한 턴
 * @returns {string} 대화 번호와 턴 번호를 이은 값
 */
export function spokenTurnKey(turn: SpokenTurn): string {
  return `${turn.conversationId}:${turn.turnIndex}`;
}

/**
 * 말로 시작한 턴의 대화를 다시 읽어 대화 판에 열지 정합니다.
 *
 * 기록된 메시지로 이미 바꿔 넣은 턴은 다시 따라가지 않습니다. 따라가면 사용자가 새 대화를 시작해도
 * 마지막으로 말한 대화가 곧바로 다시 열려, 새 대화가 열리지 않는 것처럼 보입니다.
 * @param {SpokenTurn | null} turn - 말로 시작한 턴. 없으면 null
 * @param {string | null} conversationId - 대화 판에 열려 있는 대화. 새 대화면 null
 * @param {string | null} settledKey - 기록된 메시지로 이미 바꿔 넣은 턴의 값
 * @returns {boolean} 그 턴의 대화를 다시 읽어야 하면 true
 */
export function shouldFollowSpokenTurn(
  turn: SpokenTurn | null,
  conversationId: string | null,
  settledKey: string | null,
): turn is SpokenTurn {
  if (turn === null || spokenTurnKey(turn) === settledKey) {
    return false;
  }
  // 끝난 턴은 기록된 메시지로 바꿔 넣고, 다른 대화의 턴은 그 대화를 엽니다.
  return turn.phase === "done" || conversationId !== turn.conversationId;
}

/**
 * 말로 시작한 턴을 지금 대화 판에 겹쳐 보일지 정합니다.
 * @param {ChatState} state - 대화 판의 상태
 * @param {SpokenTurn | null} turn - 말로 시작한 턴. 없으면 null
 * @param {string | null} settledKey - 기록된 메시지로 이미 바꿔 넣은 턴의 값
 * @returns {boolean} 겹쳐 보이면 true
 */
export function isSpokenTurnShown(
  state: ChatState,
  turn: SpokenTurn | null,
  settledKey: string | null,
): turn is SpokenTurn {
  if (turn === null || spokenTurnKey(turn) === settledKey) {
    return false;
  }
  // 글로 묻고 답을 받는 중에는 그 턴을 그대로 둡니다. 다른 대화의 턴은 그 대화를 연 뒤에 보입니다.
  return state.phase === "idle" && state.conversationId === turn.conversationId;
}

/**
 * 말로 시작한 턴을 겹친 대화 판의 상태를 만듭니다.
 * @param {ChatState} state - 대화 판의 상태
 * @param {SpokenTurn} turn - 겹쳐 보일 턴
 * @returns {ChatState} 들은 말과 나오는 답을 넣은 상태
 */
export function showSpokenTurn(state: ChatState, turn: SpokenTurn): ChatState {
  return {
    ...state,
    phase: "streaming",
    pendingText: turn.userText,
    isPendingSpoken: true,
    draftAnswer: turn.answerText,
    noticeCode: null,
  };
}
