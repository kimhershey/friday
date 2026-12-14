/**
 * @file windowBus.ts
 * @description 저마다 작은 창에 그린 판과 기능 창이 서로 알릴 것을 주고받습니다(UX-01~03).
 * @module common/lib/windowBus
 *
 * 한 화면에 그릴 때는 주 화면이 쥐고 있던 것(어느 기능 창이 열렸는지, 대화 판을 넓혔는지)을, 창이 나뉘면
 * 창끼리 알려야 합니다. 알리는 것은 두 가지입니다.
 * - 소식: 한 번 지나가는 것(기능 창을 열어 달라, 대화 판에 대신 적어 달라).
 * - 상태: 주인이 쥐고 있는 지금 값. 뒤늦게 뜬 창이 물으면 주인이 다시 알려 줍니다.
 * 받은 값의 모양은 받는 쪽이 확인합니다.
 */

import { openBroadcastLink, type BroadcastLink } from "@/common/lib/broadcastLink";

/** 창끼리 이야기하는 길의 이름. */
const BUS_NAME = "friday-windows";

/** 상태: 지금 열린 메뉴나 기능 창. 주인은 그 창을 그리는 창(float)입니다. 값은 `{ window: 이름 | null }` */
export const OPEN_WINDOW_TOPIC = "openWindow";

/** 소식: 메뉴나 기능 창을 열거나 닫아 달라. 값은 `{ window: 이름 | null }` */
export const OPEN_WINDOW_REQUEST_TOPIC = "openWindowRequest";

/** 소식: 대화 판에 대신 적어 보내 달라. 값은 `{ text: 글 }` */
export const CHAT_REQUEST_TOPIC = "chatRequest";

/** 상태: 대화 판을 넓혀 보는지. 주인은 대화 판의 창입니다. 값은 `{ isExpanded: 참거짓 }` */
export const CHAT_EXPANDED_TOPIC = "chatExpanded";

/** 소식: 창의 자리를 기억했거나 모두 처음 자리로 되돌렸다. 값은 `{ type: "saved", name, place }`나 `{ type: "reset" }` */
export const WINDOW_PLACES_TOPIC = "windowPlaces";

/** 창 하나를 접었거나 크기를 바꿨다는 소식(UX-02). 설정 창이 "처음 자리로"를 켤지 정하는 데 씁니다. */
export const WINDOW_SHAPES_TOPIC = "windowShapes";

/** 상태: 첫 설정 화면이 떠 있는지. 주인은 첫 설정 화면의 창입니다. 값은 `{ isActive: 참거짓 }` */
export const SETUP_ACTIVE_TOPIC = "setupActive";

/**
 * 상태: 판 하나가 처음 자리의 쌓음에서 차지하는 높이. 그 아래에 놓이는 판이 남은 높이를 셉니다.
 * 값은 `{ height: CSS 화소 }`이고, 쌓음에서 빠졌으면(감췄거나 옮겼으면) 0입니다.
 * @param {string} name - 판의 이름
 * @returns {string} 그 판의 주제 이름
 */
export function stackHeightTopic(name: string): string {
  return `stackHeight:${name}`;
}

/**
 * 받은 값에서 참거짓 하나를 읽습니다. 상태의 값은 `{ 이름: 참거짓 }` 꼴로 주고받습니다.
 * @param {unknown} value - 받은 값
 * @param {string} key - 읽을 항목의 이름
 * @returns {boolean | null} 읽은 값. 모양이 다르면 null
 */
export function readBusFlag(value: unknown, key: string): boolean | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const flag = (value as Record<string, unknown>)[key];
  return typeof flag === "boolean" ? flag : null;
}

type Listener = (value: unknown) => void;

type BusMessage = {
  topic: string;
  kind: "news" | "state" | "ask";
  value?: unknown;
};

export type WindowBus = {
  /** 소식을 보냅니다. 이 창에서 듣는 쪽과 다른 창이 모두 받습니다. */
  send: (topic: string, value: unknown) => void;
  /** 소식을 듣습니다. 그만 듣는 함수를 돌려줍니다. */
  on: (topic: string, listener: Listener) => () => void;
  /** 이 창이 주인인 상태의 지금 값을 알립니다. 뒤늦게 뜬 창이 물으면 다시 알려 줍니다. */
  setState: (topic: string, value: unknown) => void;
  /** 상태를 듣습니다. 이미 아는 값이 있으면 바로 알리고, 주인에게 지금 값을 묻습니다. */
  onState: (topic: string, listener: Listener) => () => void;
  /** 길을 닫습니다. */
  close: () => void;
};

/**
 * 받은 글의 모양을 확인합니다.
 * @param {unknown} data - 받은 글
 * @returns {BusMessage | null} 읽은 글. 모양이 다르면 null
 */
function readMessage(data: unknown): BusMessage | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const message = data as Record<string, unknown>;
  const { topic, kind } = message;
  if (typeof topic !== "string") {
    return null;
  }
  if (kind !== "news" && kind !== "state" && kind !== "ask") {
    return null;
  }
  return { topic, kind, value: message.value };
}

/**
 * 창끼리 알릴 것을 주고받는 곳을 만듭니다.
 * @param {BroadcastLink | null} link - 다른 창과 이야기하는 길. 없으면 이 창 안에서만 주고받습니다.
 * @returns {WindowBus} 소식과 상태를 보내고 듣는 함수들
 */
export function createWindowBus(link: BroadcastLink | null): WindowBus {
  const newsListeners = new Map<string, Set<Listener>>();
  const stateListeners = new Map<string, Set<Listener>>();
  // 이 창이 주인인 상태와, 주인이 누구든 마지막으로 들은 값.
  const owned = new Map<string, unknown>();
  const known = new Map<string, unknown>();

  const notify = (listeners: Map<string, Set<Listener>>, topic: string, value: unknown): void => {
    for (const listener of [...(listeners.get(topic) ?? [])]) {
      listener(value);
    }
  };

  const listen = (
    listeners: Map<string, Set<Listener>>,
    topic: string,
    listener: Listener,
  ): (() => void) => {
    const group = listeners.get(topic) ?? new Set<Listener>();
    group.add(listener);
    listeners.set(topic, group);
    return () => {
      group.delete(listener);
    };
  };

  link?.listen((data) => {
    const message = readMessage(data);
    if (message === null) {
      return;
    }
    // 1) 뒤늦게 뜬 창이 물었으면, 이 창이 주인인 상태만 다시 알립니다.
    if (message.kind === "ask") {
      if (owned.has(message.topic)) {
        const answer: BusMessage = {
          topic: message.topic,
          kind: "state",
          value: owned.get(message.topic),
        };
        link.postMessage(answer);
      }
      return;
    }
    // 2) 상태는 적어 두고 알리고, 소식은 알리기만 합니다.
    if (message.kind === "state") {
      known.set(message.topic, message.value);
      notify(stateListeners, message.topic, message.value);
      return;
    }
    notify(newsListeners, message.topic, message.value);
  });

  return {
    send: (topic, value) => {
      notify(newsListeners, topic, value);
      link?.postMessage({ topic, kind: "news", value } satisfies BusMessage);
    },
    on: (topic, listener) => listen(newsListeners, topic, listener),
    setState: (topic, value) => {
      owned.set(topic, value);
      known.set(topic, value);
      notify(stateListeners, topic, value);
      link?.postMessage({ topic, kind: "state", value } satisfies BusMessage);
    },
    onState: (topic, listener) => {
      const stop = listen(stateListeners, topic, listener);
      if (known.has(topic)) {
        listener(known.get(topic));
      }
      link?.postMessage({ topic, kind: "ask" } satisfies BusMessage);
      return stop;
    },
    close: () => {
      newsListeners.clear();
      stateListeners.clear();
      link?.close();
    },
  };
}

let sharedBus: WindowBus | null = null;

/**
 * 이 창이 쓰는 곳을 돌려줍니다. 처음 부를 때 길을 엽니다.
 * @returns {WindowBus} 창끼리 알릴 것을 주고받는 곳
 */
export function getWindowBus(): WindowBus {
  sharedBus ??= createWindowBus(openBroadcastLink(BUS_NAME));
  return sharedBus;
}
