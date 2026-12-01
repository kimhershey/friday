/**
 * @file settledMessages.ts
 * @description 멈춘 턴의 저장이 끝난 뒤의 메시지를 얻도록, 답하는 중이면 잠깐씩 기다렸다 다시 읽는 계산입니다.
 * @module features/chat/lib/settledMessages
 *
 * 정지를 누르면 브라우저의 연결이 먼저 끊기고, 백엔드는 그 뒤에 턴을 멈추고 어디까지 했는지 저장합니다.
 * 바로 읽으면 저장되기 전의 메시지를 받으므로, 백엔드가 답하는 중이라고 하는 동안은 다시 읽습니다.
 */

import type { ChatResult, ConversationMessages } from "@/features/chat/types/chat";

/** 다시 읽는 횟수의 한도와 그 사이의 간격. 합쳐서 3초쯤 기다립니다. */
export const SETTLE_ATTEMPTS = 20;
export const SETTLE_DELAY_MS = 150;

type SettleOptions = {
  /** 메시지를 한 번 읽는 함수 */
  load: () => Promise<ChatResult<ConversationMessages>>;
  /** 정한 시간만큼 기다리는 함수 */
  wait: (delayMs: number) => Promise<void>;
};

/**
 * 백엔드가 턴을 다 멈출 때까지 메시지를 다시 읽습니다.
 * @param {SettleOptions} options - 읽는 함수와 기다리는 함수
 * @returns {Promise<ChatResult<ConversationMessages>>} 마지막으로 읽은 결과.
 *   한도까지 답하는 중이면 그때 읽은 것을 그대로 돌려줍니다.
 */
export async function loadSettledMessages({
  load,
  wait,
}: SettleOptions): Promise<ChatResult<ConversationMessages>> {
  let loaded = await load();
  for (let attempt = 1; attempt < SETTLE_ATTEMPTS; attempt += 1) {
    // 읽지 못했거나 턴이 다 멈췄으면 더 기다리지 않습니다.
    const isSettled = !loaded.ok || !loaded.value.isAnswering;
    if (isSettled) {
      return loaded;
    }
    await wait(SETTLE_DELAY_MS);
    loaded = await load();
  }
  return loaded;
}
