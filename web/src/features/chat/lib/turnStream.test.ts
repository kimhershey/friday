/**
 * @file turnStream.test.ts
 * @description 답의 스트림을 사건으로 자르고 대화 판의 상태에 반영하는 계산을 확인합니다.
 * @module features/chat/lib/turnStream.test
 */

import { describe, expect, it } from "vitest";

import {
  applyTurnEvent,
  createSseDecoder,
  parseConversationMessages,
  parseTurnEvent,
  readTurnEvents,
} from "@/features/chat/lib/turnStream";
import type { ChatState, TurnEvent } from "@/features/chat/types/chat";

const USER_MESSAGE = {
  id: "m1",
  role: "user",
  text: "안녕",
  reasoning: null,
  source: "screen",
  turn_index: 0,
  interrupted: false,
  created_at: "2026-12-01T04:41:00Z",
};
const ASSISTANT_MESSAGE = { ...USER_MESSAGE, id: "m2", role: "assistant", text: "안녕하세요." };

const SENDING_STATE: ChatState = {
  phase: "sending",
  conversationId: "c1",
  messages: [],
  pendingText: "안녕",
  isPendingSpoken: false,
  draftAnswer: "",
  noticeCode: null,
};

/**
 * 글 조각들을 바이트 스트림으로 만듭니다.
 * @param {string[]} chunks - 차례로 보낼 글 조각
 * @returns {ReadableStream<Uint8Array>} 조각을 차례로 내는 스트림
 */
function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("createSseDecoder", () => {
  it("조각이 사건의 가운데에서 끊겨도 사건 단위로 내준다", () => {
    const decode = createSseDecoder();

    const first = decode('event: answer.delta\ndata: {"text":');
    const second = decode('"안녕"}\n\nevent: answer.restarted\ndata: {}\n\n');

    expect(first).toEqual([]);
    expect(second).toEqual([
      { event: "answer.delta", data: '{"text":"안녕"}' },
      { event: "answer.restarted", data: "{}" },
    ]);
  });

  it("줄 끝이 CRLF여도 읽고, 내용이 없는 덩어리는 버린다", () => {
    const decode = createSseDecoder();

    const events = decode(': keep-alive\r\n\r\nevent: turn.started\r\ndata: {"model_name":"a"}\r\n\r\n');

    expect(events).toEqual([{ event: "turn.started", data: '{"model_name":"a"}' }]);
  });
});

describe("parseTurnEvent", () => {
  it("끝난 턴의 저장된 메시지와 멈춘 까닭을 읽는다", () => {
    const data = JSON.stringify({
      outcome: "limit_reached",
      stop_reason: "time_limit",
      user_message: USER_MESSAGE,
      assistant_message: null,
    });

    const event = parseTurnEvent({ event: "turn.completed", data });

    expect(event).toEqual({
      type: "turn.completed",
      outcome: "limit_reached",
      stopReason: "time_limit",
      userMessage: {
        id: "m1",
        role: "user",
        text: "안녕",
        interrupted: false,
        isSpoken: false,
        stopReport: null,
        sources: [],
        createdAt: "2026-12-01T04:41:00Z",
      },
      assistantMessage: null,
    });
  });

  it("쓰지 않는 사건과 JSON이 아닌 내용은 버린다", () => {
    expect(parseTurnEvent({ event: "tool.started", data: '{"name":"x"}' })).toBeNull();
    expect(parseTurnEvent({ event: "answer.delta", data: "not json" })).toBeNull();
    expect(parseTurnEvent({ event: "answer.delta", data: '{"text":3}' })).toBeNull();
  });
});

describe("readTurnEvents", () => {
  it("여러 글자 바이트가 조각 사이에서 끊겨도 글이 깨지지 않는다", async () => {
    const bytes = new TextEncoder().encode('event: answer.delta\ndata: {"text":"한국어"}\n\n');
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        // "한"의 가운데에서 자릅니다.
        controller.enqueue(bytes.slice(0, 36));
        controller.enqueue(bytes.slice(36));
        controller.close();
      },
    });

    const events: TurnEvent[] = [];
    for await (const event of readTurnEvents(stream)) {
      events.push(event);
    }

    expect(events).toEqual([{ type: "answer.delta", text: "한국어" }]);
  });

  it("스트림이 끝나면 읽기를 마친다", async () => {
    const events: TurnEvent[] = [];
    for await (const event of readTurnEvents(streamOf(['event: turn.started\ndata: {"model_name":"a"}\n\n']))) {
      events.push(event);
    }

    expect(events).toEqual([{ type: "turn.started", modelName: "a" }]);
  });
});

describe("applyTurnEvent", () => {
  it("답의 조각을 이어 붙이고, 다시 생성하면 받은 답을 버린다", () => {
    const streaming = applyTurnEvent(SENDING_STATE, { type: "answer.delta", text: "안녕" });
    const longer = applyTurnEvent(streaming, { type: "answer.delta", text: "하세요" });
    const restarted = applyTurnEvent(longer, { type: "answer.restarted" });

    expect(streaming.phase).toBe("streaming");
    expect(longer.draftAnswer).toBe("안녕하세요");
    expect(restarted.draftAnswer).toBe("");
  });

  it("턴이 끝나면 저장된 메시지로 바꿔 넣는다", () => {
    const completed = parseTurnEvent({
      event: "turn.completed",
      data: JSON.stringify({
        outcome: "completed",
        stop_reason: null,
        user_message: USER_MESSAGE,
        assistant_message: ASSISTANT_MESSAGE,
      }),
    });
    expect(completed).not.toBeNull();

    const state = applyTurnEvent({ ...SENDING_STATE, draftAnswer: "안녕하" }, completed as TurnEvent);

    expect(state.phase).toBe("idle");
    expect(state.messages.map((message) => message.id)).toEqual(["m1", "m2"]);
    expect(state.pendingText).toBeNull();
    expect(state.draftAnswer).toBe("");
    expect(state.noticeCode).toBeNull();
  });

  it("한도나 오류로 끝나면 그 까닭을 알린다", () => {
    const failed: TurnEvent = {
      type: "turn.completed",
      outcome: "failed",
      stopReason: null,
      userMessage: null,
      assistantMessage: null,
    };
    const limited: TurnEvent = { ...failed, outcome: "limit_reached", stopReason: "time_limit" };

    expect(applyTurnEvent(SENDING_STATE, failed).noticeCode).toBe("turn_failed");
    expect(applyTurnEvent(SENDING_STATE, limited).noticeCode).toBe("time_limit");
    // 사용자의 말이 저장되지 않았으면 보낸 글을 그대로 둡니다.
    expect(applyTurnEvent(SENDING_STATE, failed).pendingText).toBe("안녕");
  });
});

describe("parseConversationMessages", () => {
  it("대화와 메시지를 읽고, 모양이 다른 메시지가 있으면 받지 않는다", () => {
    const conversation = { id: "c1", title: null, created_at: "t", updated_at: "2026-12-01T04:41:00Z" };

    const parsed = parseConversationMessages({ conversation, items: [USER_MESSAGE, ASSISTANT_MESSAGE] });
    const malformed = parseConversationMessages({ conversation, items: [{ id: "m3", role: "system" }] });

    expect(parsed?.conversation).toEqual({ id: "c1", title: null, updatedAt: "2026-12-01T04:41:00Z" });
    expect(parsed?.messages).toHaveLength(2);
    expect(malformed).toBeNull();
  });

  it("턴을 멈춘 알림은 그때까지 한 일과 함께 읽고, 한 일이 없으면 받지 않는다", () => {
    const conversation = { id: "c1", title: null, created_at: "t", updated_at: "2026-12-01T04:41:00Z" };
    const stopReport = { done: ["기억하기"], failed: [], unfinished: [], skipped: ["기억 지우기"] };
    const notice = {
      ...USER_MESSAGE,
      id: "m3",
      role: "notice",
      text: "",
      source: "system_event",
      interrupted: true,
      stop_report: stopReport,
    };

    const parsed = parseConversationMessages({ conversation, items: [USER_MESSAGE, notice] });
    const withoutReport = parseConversationMessages({
      conversation,
      items: [{ ...notice, stop_report: null }],
    });

    expect(parsed?.messages.map((message) => message.stopReport)).toEqual([null, stopReport]);
    expect(withoutReport).toBeNull();
  });

  it("답에 붙은 웹 출처를 읽고, 없으면 빈 목록으로 둔다", () => {
    const conversation = { id: "c1", title: null, created_at: "t", updated_at: "2026-12-01T04:41:00Z" };
    const sources = [{ title: "서울 날씨 - 기상청", url: "https://www.weather.go.kr/w/index.do" }];
    const searched = { ...ASSISTANT_MESSAGE, id: "m4", sources };

    const parsed = parseConversationMessages({ conversation, items: [USER_MESSAGE, searched] });

    expect(parsed?.messages.map((message) => message.sources)).toEqual([[], sources]);
  });

  it("말로 한 입력과 글로 한 입력을 출처로 가린다", () => {
    const conversation = { id: "c1", title: null, created_at: "t", updated_at: "2026-12-01T04:41:00Z" };
    const spoken = { ...USER_MESSAGE, id: "m3", source: "voice" };

    const parsed = parseConversationMessages({ conversation, items: [USER_MESSAGE, spoken] });

    expect(parsed?.messages.map((message) => message.isSpoken)).toEqual([false, true]);
  });
});
