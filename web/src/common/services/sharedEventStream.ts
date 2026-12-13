/**
 * @file sharedEventStream.ts
 * @description 같은 사건 스트림을 여러 창이 연결 하나로 나눠 받게 합니다.
 * @module common/services/sharedEventStream
 *
 * 프라이데이의 판과 기능 창은 저마다 작은 창에 그립니다(UX-01~03). 창마다 스트림을 따로 열면 브라우저가 한 서버에
 * 여는 연결의 수(여섯)를 스트림이 다 써서 다른 요청이 멈춥니다. 그래서 창 하나만 스트림을 열고(맡은 창),
 * 받은 사건을 같은 출처의 다른 창에 그대로 전합니다. 맡은 창이 닫히면 남은 창 하나가 이어받습니다.
 * - 누가 맡을지는 브라우저의 잠금(Web Locks)으로 정합니다.
 * - 뒤늦게 뜬 창에는 사건 이름마다 마지막으로 받은 값을 전해, 스트림을 새로 연 것처럼 지금 상태를 알게 합니다.
 *   지나가면 그만인 사건(소리 크기처럼)은 전하지 않습니다.
 * - 다른 창과 이야기할 길이 없는 곳(오래된 브라우저, 시험)에서는 이 창만의 스트림을 엽니다.
 */

import { openBroadcastLink, type BroadcastLink } from "@/common/lib/broadcastLink";
import { createSseParser } from "@/common/lib/sseParser";

export type StreamHandlers = {
  /** 사건 하나를 받았을 때. 내용은 스트림에 실려 온 글 그대로입니다. */
  onEvent: (name: string, data: string) => void;
  /** 스트림이 끊겼을 때. 다시 이어지면 지금 상태의 사건들이 다시 옵니다. */
  onDown: () => void;
};

export type SharedStreamOptions = {
  /** 스트림의 경로 */
  path: string;
  /** 지나가면 그만인 사건의 이름. 뒤늦게 뜬 창에 전하지 않습니다. */
  transientEvents: readonly string[];
  /** 스트림이 끊겼을 때 다시 열기까지 기다리는 시간(ms) */
  reconnectDelayMs: number;
};

/** 창끼리 주고받는 글. */
type StreamMessage =
  | { type: "hello"; from: string }
  | { type: "event"; name: string; data: string }
  | { type: "down" }
  | { type: "replay"; to: string; events: [string, string][]; isDown: boolean };

/** 스트림을 여는 데 쓰는 브라우저의 기능. 시험에서는 가짜로 바꿉니다. */
export type SharedStreamEnvironment = {
  /** 창끼리 이야기할 길을 엽니다. 길이 없으면 null */
  createChannel: (name: string) => BroadcastLink | null;
  /**
   * 잠금을 청합니다. 잠금을 얻으면 `hold`를 부르고, `hold`가 끝날 때까지 쥡니다.
   * 잠금을 쓸 수 없으면 null을 돌려줍니다.
   */
  requestLock: (
    name: string,
    signal: AbortSignal,
    hold: () => Promise<void>,
  ) => Promise<unknown> | null;
  /** 스트림을 열고, 끊기면 다시 엽니다. 닫는 함수를 돌려줍니다. */
  openSource: (path: string, reconnectDelayMs: number, handlers: StreamHandlers) => () => void;
  /** 이 창을 가리키는 이름을 만듭니다. */
  createId: () => string;
};

/**
 * 스트림을 fetch로 열어 사건을 읽고, 끊기면 다시 엽니다. 사건의 이름을 가리지 않고 모두 알립니다.
 * @param {string} path - 스트림의 경로
 * @param {number} reconnectDelayMs - 다시 열기까지 기다리는 시간(ms)
 * @param {StreamHandlers} handlers - 사건과 끊김을 받을 함수
 * @returns {() => void} 스트림을 닫는 함수
 */
export function openFetchEventSource(
  path: string,
  reconnectDelayMs: number,
  handlers: StreamHandlers,
): () => void {
  let isClosed = false;
  let controller: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  /** 스트림을 한 번 열어 끝까지 읽습니다. 열지 못했거나 끊기면 돌아옵니다. */
  const readOnce = async (): Promise<void> => {
    controller = new AbortController();
    const response = await fetch(path, {
      headers: { Accept: "text/event-stream" },
      cache: "no-store",
      signal: controller.signal,
    });
    if (!response.ok || response.body === null) {
      return;
    }
    const feed = createSseParser((event) => {
      if (!isClosed) {
        handlers.onEvent(event.name, event.data);
      }
    });
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) {
        return;
      }
      feed(decoder.decode(value, { stream: true }));
    }
  };

  const run = async (): Promise<void> => {
    try {
      await readOnce();
    } catch {
      // 닿지 못했거나 읽다가 끊겼습니다. 아래에서 다시 엽니다.
    }
    if (isClosed) {
      return;
    }
    handlers.onDown();
    retryTimer = setTimeout(() => void run(), reconnectDelayMs);
  };

  void run();

  return () => {
    isClosed = true;
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
    }
    controller?.abort();
  };
}

/**
 * 브라우저의 기능으로 스트림을 나눠 쓰는 환경을 만듭니다.
 * @returns {SharedStreamEnvironment} 브라우저의 BroadcastChannel과 잠금을 쓰는 환경
 */
export function browserStreamEnvironment(): SharedStreamEnvironment {
  return {
    createChannel: openBroadcastLink,
    requestLock: (name, signal, hold) => {
      if (typeof navigator === "undefined" || navigator.locks === undefined) {
        return null;
      }
      return navigator.locks.request(name, { signal }, hold);
    },
    openSource: openFetchEventSource,
    createId: () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
  };
}

/**
 * 다른 창이 보낸 글의 모양을 확인합니다.
 * @param {unknown} data - 받은 글
 * @returns {StreamMessage | null} 읽은 글. 모양이 다르면 null
 */
function readMessage(data: unknown): StreamMessage | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const message = data as Record<string, unknown>;
  if (message.type === "down") {
    return { type: "down" };
  }
  if (message.type === "hello" && typeof message.from === "string") {
    return { type: "hello", from: message.from };
  }
  if (
    message.type === "event" &&
    typeof message.name === "string" &&
    typeof message.data === "string"
  ) {
    return { type: "event", name: message.name, data: message.data };
  }
  if (message.type === "replay" && typeof message.to === "string" && Array.isArray(message.events)) {
    const events: [string, string][] = [];
    for (const item of message.events) {
      const isPair = Array.isArray(item) && item.length === 2;
      if (!isPair || typeof item[0] !== "string" || typeof item[1] !== "string") {
        return null;
      }
      events.push([item[0], item[1]]);
    }
    return { type: "replay", to: message.to, events, isDown: message.isDown === true };
  }
  return null;
}

/**
 * 스트림을 다른 창과 나눠 받습니다. 맡은 창이 없으면 이 창이 스트림을 엽니다.
 * @param {SharedStreamOptions} options - 스트림의 경로와 지나가는 사건의 이름
 * @param {StreamHandlers} handlers - 사건과 끊김을 받을 함수
 * @param {SharedStreamEnvironment} [environment] - 브라우저의 기능. 시험에서 바꿉니다.
 * @returns {() => void} 그만 받는 함수
 */
export function openSharedEventStream(
  options: SharedStreamOptions,
  handlers: StreamHandlers,
  environment: SharedStreamEnvironment = browserStreamEnvironment(),
): () => void {
  const { path, reconnectDelayMs } = options;
  const sharedName = `friday-stream:${path}`;
  const channel = environment.createChannel(sharedName);
  // 다른 창과 이야기할 길이 없으면 이 창만의 스트림을 엽니다.
  if (channel === null) {
    return environment.openSource(path, reconnectDelayMs, handlers);
  }

  const id = environment.createId();
  const transient = new Set(options.transientEvents);
  // 맡은 창이 뒤늦게 뜬 창에 전하려고 들고 있는, 사건 이름마다의 마지막 값.
  const lastValues = new Map<string, string>();
  let isClosed = false;
  let isLeading = false;
  let isSourceDown = false;
  // 다른 창이 전해 준 사건을 받은 적이 있는지. 이어받을 때 끊김을 알릴지 가립니다.
  let hasHeardLeader = false;
  let closeSource: (() => void) | null = null;
  let release: (() => void) | null = null;

  /** 이 창이 스트림을 맡습니다. 받은 사건을 이 창에 알리고 다른 창에 전합니다. */
  const lead = (): void => {
    isLeading = true;
    // 맡던 창이 닫혀 이어받았으면 그사이의 사건을 놓쳤을 수 있으므로, 끊겼다가 이어진 것으로 알립니다.
    if (hasHeardLeader) {
      handlers.onDown();
      channel.postMessage({ type: "down" } satisfies StreamMessage);
    }
    closeSource = environment.openSource(path, reconnectDelayMs, {
      onEvent: (name, data) => {
        isSourceDown = false;
        if (!transient.has(name)) {
          lastValues.set(name, data);
        }
        handlers.onEvent(name, data);
        channel.postMessage({ type: "event", name, data } satisfies StreamMessage);
      },
      onDown: () => {
        isSourceDown = true;
        lastValues.clear();
        handlers.onDown();
        channel.postMessage({ type: "down" } satisfies StreamMessage);
      },
    });
  };

  channel.listen((data) => {
    const message = readMessage(data);
    if (message === null || isClosed) {
      return;
    }
    // 1) 맡은 창이면, 뒤늦게 뜬 창에 지금 상태를 전합니다.
    if (message.type === "hello") {
      if (isLeading) {
        const replay: StreamMessage = {
          type: "replay",
          to: message.from,
          events: [...lastValues.entries()],
          isDown: isSourceDown,
        };
        channel.postMessage(replay);
      }
      return;
    }
    // 2) 맡은 창이 아니면, 전해 준 사건과 끊김을 그대로 받습니다.
    if (isLeading) {
      return;
    }
    if (message.type === "event") {
      hasHeardLeader = true;
      handlers.onEvent(message.name, message.data);
      return;
    }
    if (message.type === "down") {
      handlers.onDown();
      return;
    }
    if (message.to !== id) {
      return;
    }
    hasHeardLeader = true;
    if (message.isDown) {
      handlers.onDown();
    }
    for (const [name, value] of message.events) {
      handlers.onEvent(name, value);
    }
  });

  // 잠금을 얻은 창이 스트림을 맡고, 닫힐 때까지 잠금을 쥡니다.
  const abort = new AbortController();
  const hold = (): Promise<void> =>
    new Promise<void>((resolve) => {
      if (isClosed) {
        resolve();
        return;
      }
      release = resolve;
      lead();
    });
  const waiting = environment.requestLock(sharedName, abort.signal, hold);
  if (waiting === null) {
    // 잠금을 쓸 수 없으면 누가 맡을지 정할 수 없으므로, 이 창만의 스트림을 엽니다.
    channel.close();
    return environment.openSource(path, reconnectDelayMs, handlers);
  }
  // 기다리다가 그만두면 잠금이 거절로 끝납니다. 할 일이 없습니다.
  waiting.catch(() => undefined);

  // 맡은 창이 이미 있으면 지금 상태를 전해 달라고 합니다.
  channel.postMessage({ type: "hello", from: id } satisfies StreamMessage);

  return () => {
    isClosed = true;
    abort.abort();
    closeSource?.();
    release?.();
    channel.close();
  };
}
