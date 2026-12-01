/**
 * @file useConversation.ts
 * @description 대화 판의 상태를 관리하는 훅 — 최근 대화를 이어 받고, 말을 보내고, 답을 생성되는 대로 받습니다.
 * @module features/chat/hooks/useConversation
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { applyTurnEvent } from "@/features/chat/lib/turnStream";
import {
  requestLatestConversation,
  requestMessages,
  requestNewConversation,
  requestTurn,
} from "@/features/chat/services/chatClient";
import type { ChatState, TurnEvent } from "@/features/chat/types/chat";

/** 답이 끝났다는 사건 없이 스트림이 끊겼을 때의 안내 코드. */
const STREAM_INTERRUPTED_CODE = "stream_interrupted";

const INITIAL_STATE: ChatState = {
  phase: "loading",
  conversationId: null,
  messages: [],
  pendingText: null,
  draftAnswer: "",
  noticeCode: null,
};

export type ConversationView = {
  state: ChatState;
  /** 답을 기다리거나 받는 중인지. 이 동안에는 새 말을 보내지 않습니다. */
  isBusy: boolean;
  /**
   * 말을 보냅니다.
   * @returns 답의 스트림이 열렸으면 true. 보내지 못했으면 false(입력란에 글을 되돌려 놓습니다)
   */
  send: (text: string) => Promise<boolean>;
  /** 답을 받는 중이면 멈춥니다. */
  stop: () => void;
  /** 새 대화를 시작합니다. 대화는 첫 말을 보낼 때 만들어집니다. */
  startNew: () => void;
};

/**
 * 대화 판의 상태와 동작을 돌려줍니다.
 * @returns {ConversationView} 상태, 보내기, 정지, 새 대화
 */
export function useConversation(): ConversationView {
  const [state, setState] = useState<ChatState>(INITIAL_STATE);
  const turnAbortRef = useRef<AbortController | null>(null);

  // 처음 열릴 때: 가장 최근 대화가 있으면 그 메시지를 이어 받습니다.
  useEffect(() => {
    const abortController = new AbortController();

    const loadLatest = async (): Promise<void> => {
      const latest = await requestLatestConversation(abortController.signal);
      if (abortController.signal.aborted) {
        return;
      }
      if (!latest.ok) {
        setState((previous) => ({ ...previous, phase: "idle", noticeCode: latest.code }));
        return;
      }
      if (latest.value === null) {
        setState((previous) => ({ ...previous, phase: "idle" }));
        return;
      }

      const loaded = await requestMessages(latest.value.id, abortController.signal);
      if (abortController.signal.aborted) {
        return;
      }
      if (!loaded.ok) {
        setState((previous) => ({ ...previous, phase: "idle", noticeCode: loaded.code }));
        return;
      }
      setState((previous) => ({
        ...previous,
        phase: "idle",
        conversationId: loaded.value.conversation.id,
        messages: loaded.value.messages,
      }));
    };

    void loadLatest();
    return () => {
      abortController.abort();
      turnAbortRef.current?.abort();
    };
  }, []);

  /** 저장된 메시지를 다시 읽어 화면을 맞춥니다. 멈췄거나 끊긴 뒤에 부릅니다. */
  const resync = useCallback(async (conversationId: string, noticeCode: string | null) => {
    const loaded = await requestMessages(conversationId);
    setState((previous) => ({
      ...previous,
      phase: "idle",
      messages: loaded.ok ? loaded.value.messages : previous.messages,
      pendingText: null,
      draftAnswer: "",
      noticeCode,
    }));
  }, []);

  /** 답의 사건을 끝까지 받아 상태에 반영합니다. */
  const consume = useCallback(
    async (conversationId: string, events: AsyncGenerator<TurnEvent>, signal: AbortSignal) => {
      let didComplete = false;
      try {
        for await (const event of events) {
          didComplete = didComplete || event.type === "turn.completed";
          setState((previous) => applyTurnEvent(previous, event));
        }
      } catch {
        // 정지를 눌렀거나 연결이 끊긴 경우입니다. 아래에서 저장된 내용으로 맞춥니다.
      }
      if (didComplete) {
        return;
      }
      await resync(conversationId, signal.aborted ? null : STREAM_INTERRUPTED_CODE);
    },
    [resync],
  );

  const isBusy = state.phase !== "idle";
  const currentConversationId = state.conversationId;

  const send = useCallback(
    async (text: string): Promise<boolean> => {
      const trimmed = text.trim();
      if (trimmed === "" || isBusy) {
        return false;
      }
      const abortController = new AbortController();
      turnAbortRef.current = abortController;
      setState((previous) => ({
        ...previous,
        phase: "sending",
        pendingText: trimmed,
        draftAnswer: "",
        noticeCode: null,
      }));

      const fail = (code: string | null): false => {
        setState((previous) => ({ ...previous, phase: "idle", pendingText: null, noticeCode: code }));
        return false;
      };

      // 1) 대화가 아직 없으면 먼저 만듭니다.
      let conversationId = currentConversationId;
      if (conversationId === null) {
        const created = await requestNewConversation();
        if (!created.ok) {
          return fail(created.code);
        }
        conversationId = created.value.id;
        const createdId = conversationId;
        setState((previous) => ({ ...previous, conversationId: createdId }));
      }

      // 2) 말을 보내고 답의 스트림을 엽니다.
      const turn = await requestTurn(conversationId, trimmed, abortController.signal);
      if (!turn.ok) {
        // 열기 전에 정지를 눌렀으면 오류로 알리지 않습니다.
        return fail(abortController.signal.aborted ? null : turn.code);
      }

      // 3) 답은 뒤에서 이어 받습니다. 여기서는 보냈다는 것만 알립니다.
      void consume(conversationId, turn.value, abortController.signal);
      return true;
    },
    [consume, currentConversationId, isBusy],
  );

  const stop = useCallback(() => {
    turnAbortRef.current?.abort();
  }, []);

  const startNew = useCallback(() => {
    setState((previous) => {
      if (previous.phase !== "idle") {
        return previous;
      }
      return { ...INITIAL_STATE, phase: "idle" };
    });
  }, []);

  return { state, isBusy, send, stop, startNew };
}
