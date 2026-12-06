/**
 * @file useChatRequest.ts
 * @description 화면의 다른 곳(작업 창의 실행 단추 등)이 대화 판에 대신 적어 달라고 한 말을 보내는 훅 — 답을 받는 중이면 끝날 때까지 기다렸다가 한 번만 보냅니다.
 * @module features/chat/hooks/useChatRequest
 */

"use client";

import { useEffect, useRef } from "react";

import type { ChatRequest } from "@/features/chat/types/chat";

/** 대화 판이 대신 보낼 말과 그것을 보내는 데 쓰는 것. */
export type ChatRequestFeed = {
  /** 대신 보낼 말. 없으면 null */
  request: ChatRequest | null;
  /** 답을 기다리거나 받는 중인지. 이 동안에는 보내지 않고 기다립니다. */
  isBusy: boolean;
  /** 말을 보냅니다. */
  send: (text: string) => Promise<boolean>;
  /** 보내기를 시작했으니 그 말을 치우라고 알립니다. */
  onTaken?: () => void;
};

/**
 * 대신 적어 달라고 한 말이 오면 대화 판이 한가할 때 보냅니다.
 * @param {ChatRequestFeed} feed - 보낼 말, 바쁜지, 보내는 함수, 치우는 함수
 */
export function useChatRequest({ request, isBusy, send, onTaken }: ChatRequestFeed): void {
  // 같은 말을 두 번 보내지 않게, 이미 보낸 말의 번호를 기억합니다.
  const sentIdRef = useRef<number | null>(null);

  useEffect(() => {
    if (request === null || isBusy) {
      return;
    }
    if (sentIdRef.current === request.id) {
      return;
    }
    sentIdRef.current = request.id;
    const run = async (): Promise<void> => {
      await send(request.text);
      onTaken?.();
    };
    void run();
  }, [request, isBusy, send, onTaken]);
}
