/**
 * @file settledMessages.test.ts
 * @description 멈춘 턴의 저장이 끝날 때까지 메시지를 다시 읽는 계산을 확인합니다.
 * @module features/chat/lib/settledMessages.test
 */

import { describe, expect, it, vi } from "vitest";

import {
  SETTLE_ATTEMPTS,
  SETTLE_DELAY_MS,
  loadSettledMessages,
} from "@/features/chat/lib/settledMessages";
import type { ChatResult, ConversationMessages } from "@/features/chat/types/chat";

/**
 * 읽은 결과 하나를 만듭니다.
 * @param {boolean} isAnswering - 백엔드가 아직 답하는 중인지
 * @returns {ChatResult<ConversationMessages>} 읽은 결과
 */
function loaded(isAnswering: boolean): ChatResult<ConversationMessages> {
  const conversation = { id: "c1", title: null, updatedAt: "2026-12-01T06:00:00Z" };
  return { ok: true, value: { conversation, messages: [], isAnswering } };
}

describe("loadSettledMessages", () => {
  it("답하는 중이면 기다렸다 다시 읽고, 다 멈추면 그 결과를 돌려준다", async () => {
    const load = vi
      .fn<() => Promise<ChatResult<ConversationMessages>>>()
      .mockResolvedValueOnce(loaded(true))
      .mockResolvedValueOnce(loaded(true))
      .mockResolvedValue(loaded(false));
    const wait = vi.fn<(delayMs: number) => Promise<void>>().mockResolvedValue();

    const result = await loadSettledMessages({ load, wait });

    expect(result).toEqual(loaded(false));
    expect(load).toHaveBeenCalledTimes(3);
    expect(wait).toHaveBeenCalledTimes(2);
    expect(wait).toHaveBeenCalledWith(SETTLE_DELAY_MS);
  });

  it("이미 멈췄거나 읽지 못했으면 한 번만 읽는다", async () => {
    const wait = vi.fn<(delayMs: number) => Promise<void>>().mockResolvedValue();
    const settled = vi.fn<() => Promise<ChatResult<ConversationMessages>>>().mockResolvedValue(loaded(false));
    const failed = vi
      .fn<() => Promise<ChatResult<ConversationMessages>>>()
      .mockResolvedValue({ ok: false, code: "request_failed" });

    await loadSettledMessages({ load: settled, wait });
    const failure = await loadSettledMessages({ load: failed, wait });

    expect(settled).toHaveBeenCalledTimes(1);
    expect(failed).toHaveBeenCalledTimes(1);
    expect(failure).toEqual({ ok: false, code: "request_failed" });
    expect(wait).not.toHaveBeenCalled();
  });

  it("한도까지 답하는 중이면 마지막으로 읽은 것을 돌려준다", async () => {
    const load = vi.fn<() => Promise<ChatResult<ConversationMessages>>>().mockResolvedValue(loaded(true));
    const wait = vi.fn<(delayMs: number) => Promise<void>>().mockResolvedValue();

    const result = await loadSettledMessages({ load, wait });

    expect(result).toEqual(loaded(true));
    expect(load).toHaveBeenCalledTimes(SETTLE_ATTEMPTS);
  });
});
