/**
 * @file turnStream.ts
 * @description 답을 보내는 사건 스트림(text/event-stream)을 풀고, 사건을 대화 판의 상태에 반영합니다.
 * @module features/chat/lib/turnStream
 */

import { isRecord } from "@/common/lib/apiError";
import { parseSources } from "@/features/chat/lib/sources";
import { parseStopReport } from "@/features/chat/lib/stopReport";
import {
  CHAT_ROLES,
  type ChatMessage,
  type ChatRole,
  type ChatState,
  type ConversationMessages,
  type ConversationSummary,
  type TurnEvent,
} from "@/features/chat/types/chat";

const EVENT_PREFIX = "event:";
const DATA_PREFIX = "data:";
const COMPLETED_OUTCOME = "completed";
/** 말로 한 입력에 백엔드가 붙이는 출처 값. */
const SPOKEN_SOURCE = "voice";
/** 턴을 멈춘 알림의 역할. */
const NOTICE_ROLE: ChatRole = "notice";

/** 스트림에서 읽은 사건 하나의 원문. */
export type RawSseEvent = {
  event: string;
  data: string;
};

/**
 * 값이 메시지의 역할인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 역할이면 true
 */
function isChatRole(value: unknown): value is ChatRole {
  return CHAT_ROLES.some((role) => role === value);
}

/**
 * 백엔드가 준 메시지 하나를 읽습니다.
 * @param {unknown} data - 메시지의 JSON
 * @returns {ChatMessage | null} 읽은 메시지. 모양이 다르면 null
 */
export function parseMessage(data: unknown): ChatMessage | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, role, text, created_at: createdAt } = data;
  const hasShape = typeof id === "string" && typeof text === "string" && typeof createdAt === "string";
  if (!hasShape || !isChatRole(role)) {
    return null;
  }
  // 멈춘 알림은 글 대신 그때까지 한 일을 담습니다. 없으면 그릴 것이 없어 읽지 않습니다.
  const stopReport = role === NOTICE_ROLE ? parseStopReport(data.stop_report) : null;
  if (role === NOTICE_ROLE && stopReport === null) {
    return null;
  }
  return {
    id,
    role,
    text,
    createdAt,
    interrupted: data.interrupted === true,
    isSpoken: data.source === SPOKEN_SOURCE,
    stopReport,
    sources: parseSources(data.sources),
  };
}

/**
 * 백엔드가 준 대화 목록의 한 줄을 읽습니다.
 * @param {unknown} data - 대화의 JSON
 * @returns {ConversationSummary | null} 읽은 대화. 모양이 다르면 null
 */
export function parseConversation(data: unknown): ConversationSummary | null {
  if (!isRecord(data) || typeof data.id !== "string" || typeof data.updated_at !== "string") {
    return null;
  }
  const title = typeof data.title === "string" ? data.title : null;
  return { id: data.id, title, updatedAt: data.updated_at };
}

/**
 * 대화의 메시지 목록 응답을 읽습니다.
 * @param {unknown} data - 응답의 JSON
 * @returns {ConversationMessages | null} 대화와 메시지. 모양이 다르면 null
 */
export function parseConversationMessages(data: unknown): ConversationMessages | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const conversation = parseConversation(data.conversation);
  if (conversation === null) {
    return null;
  }
  const messages: ChatMessage[] = [];
  for (const item of data.items) {
    const message = parseMessage(item);
    if (message === null) {
      return null;
    }
    messages.push(message);
  }
  return { conversation, messages, isAnswering: data.answering === true };
}

/**
 * 스트림의 사건 하나를 화면이 쓰는 사건으로 바꿉니다.
 * @param {RawSseEvent} raw - 사건의 이름과 내용
 * @returns {TurnEvent | null} 화면이 쓰는 사건. 쓰지 않는 사건이거나 모양이 다르면 null
 */
export function parseTurnEvent(raw: RawSseEvent): TurnEvent | null {
  let data: unknown;
  try {
    data = JSON.parse(raw.data);
  } catch {
    return null;
  }
  if (!isRecord(data)) {
    return null;
  }

  if (raw.event === "turn.started" && typeof data.model_name === "string") {
    return { type: "turn.started", modelName: data.model_name };
  }
  if (raw.event === "answer.delta" && typeof data.text === "string") {
    return { type: "answer.delta", text: data.text };
  }
  if (raw.event === "answer.restarted") {
    return { type: "answer.restarted" };
  }
  if (raw.event === "turn.completed" && typeof data.outcome === "string") {
    return {
      type: "turn.completed",
      outcome: data.outcome,
      stopReason: typeof data.stop_reason === "string" ? data.stop_reason : null,
      userMessage: parseMessage(data.user_message),
      assistantMessage: parseMessage(data.assistant_message),
    };
  }
  // 추론 내용과 도구 사건은 해당 기능을 만드는 단계에서 씁니다.
  return null;
}

/**
 * 사건 하나의 글(빈 줄 사이의 덩어리)을 이름과 내용으로 나눕니다.
 * @param {string} block - "event: ...\ndata: ..." 꼴의 글
 * @returns {RawSseEvent | null} 이름과 내용. 내용이 없으면 null
 */
function parseBlock(block: string): RawSseEvent | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(EVENT_PREFIX)) {
      event = line.slice(EVENT_PREFIX.length).trim();
    } else if (line.startsWith(DATA_PREFIX)) {
      dataLines.push(line.slice(DATA_PREFIX.length).trimStart());
    }
  }
  if (dataLines.length === 0) {
    return null;
  }
  return { event, data: dataLines.join("\n") };
}

/**
 * 조각으로 오는 글을 모아 사건 단위로 잘라 주는 해석기를 만듭니다.
 * @returns {(chunk: string) => RawSseEvent[]} 글 조각을 받아 그때까지 끝난 사건을 내주는 함수
 */
export function createSseDecoder(): (chunk: string) => RawSseEvent[] {
  let buffer = "";

  return (chunk) => {
    buffer += chunk.replace(/\r\n/g, "\n");
    const events: RawSseEvent[] = [];

    // 빈 줄이 사건의 끝입니다. 끝나지 않은 뒷부분은 다음 조각을 기다립니다.
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const event = parseBlock(buffer.slice(0, boundary));
      if (event !== null) {
        events.push(event);
      }
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
    }
    return events;
  };
}

/**
 * 답의 스트림을 읽어 화면이 쓰는 사건을 차례로 내줍니다.
 * @param {ReadableStream<Uint8Array>} stream - 웹 서버가 보내는 사건 스트림
 * @returns {AsyncGenerator<TurnEvent>} 화면이 쓰는 사건
 */
export async function* readTurnEvents(stream: ReadableStream<Uint8Array>): AsyncGenerator<TurnEvent> {
  const reader = stream.getReader();
  const textDecoder = new TextDecoder();
  const decode = createSseDecoder();

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        return;
      }
      for (const raw of decode(textDecoder.decode(value, { stream: true }))) {
        const event = parseTurnEvent(raw);
        if (event !== null) {
          yield event;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

/**
 * 스트림의 사건 하나를 대화 판의 상태에 반영합니다.
 * @param {ChatState} state - 지금의 상태
 * @param {TurnEvent} event - 받은 사건
 * @returns {ChatState} 사건을 반영한 상태
 */
export function applyTurnEvent(state: ChatState, event: TurnEvent): ChatState {
  if (event.type === "turn.started") {
    return { ...state, phase: "streaming" };
  }
  if (event.type === "answer.delta") {
    return { ...state, phase: "streaming", draftAnswer: state.draftAnswer + event.text };
  }
  if (event.type === "answer.restarted") {
    // 지금까지 받은 답은 버리고 다시 받습니다(한국어 점검에서 다시 생성한 경우).
    return { ...state, draftAnswer: "" };
  }

  // 턴이 끝남: 저장된 메시지로 바꿔 넣고, 한도나 오류로 멈췄으면 그 까닭을 알립니다.
  const saved = [event.userMessage, event.assistantMessage].filter(
    (message): message is NonNullable<typeof message> => message !== null,
  );
  const didComplete = event.outcome === COMPLETED_OUTCOME;
  return {
    ...state,
    phase: "idle",
    messages: [...state.messages, ...saved],
    pendingText: event.userMessage === null ? state.pendingText : null,
    draftAnswer: "",
    noticeCode: didComplete ? null : (event.stopReason ?? "turn_failed"),
  };
}
