/**
 * @file broadcastLink.ts
 * @description 같은 출처의 창끼리 글을 주고받는 길을 엽니다(브라우저의 BroadcastChannel).
 * @module common/lib/broadcastLink
 *
 * 프라이데이의 판과 기능 창은 저마다 작은 창에 그립니다(UX-01~03). 창끼리는 이 길로 이야기합니다.
 * 보낸 글은 다른 창에만 닿고, 보낸 길에는 돌아오지 않습니다.
 */

/** 창끼리 글을 주고받는 길. 시험에서는 가짜로 바꿉니다. */
export type BroadcastLink = {
  /** 다른 창에 글을 보냅니다. 글은 복사되어 갑니다. */
  postMessage: (message: unknown) => void;
  /** 다른 창이 보낸 글을 받을 함수를 정합니다. 하나만 둡니다. */
  listen: (listener: (data: unknown) => void) => void;
  /** 길을 닫습니다. */
  close: () => void;
};

/**
 * 이름이 같은 길을 엽니다.
 * @param {string} name - 길의 이름. 같은 이름을 연 창끼리 이야기합니다.
 * @returns {BroadcastLink | null} 길. 브라우저가 이 기능을 모르면 null
 */
export function openBroadcastLink(name: string): BroadcastLink | null {
  if (typeof BroadcastChannel === "undefined") {
    return null;
  }
  const channel = new BroadcastChannel(name);
  return {
    postMessage: (message) => channel.postMessage(message),
    listen: (listener) => {
      channel.onmessage = (event: MessageEvent<unknown>) => listener(event.data);
    },
    close: () => channel.close(),
  };
}
