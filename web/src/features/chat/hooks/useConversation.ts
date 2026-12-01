/**
 * @file useConversation.ts
 * @description 대화 판의 상태를 관리하는 훅 — 최근 대화를 이어 받고, 말을 보내고, 답을 생성되는 대로 받습니다. 말로 시작한 턴도 같은 목록에 보입니다.
 * @module features/chat/hooks/useConversation
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { loadSettledMessages } from "@/features/chat/lib/settledMessages";
import { isSpokenTurnShown, showSpokenTurn, spokenTurnKey } from "@/features/chat/lib/spokenTurn";
import { applyTurnEvent } from "@/features/chat/lib/turnStream";
import {
  requestLatestConversation,
  requestMessages,
  requestNewConversation,
  requestTurn,
} from "@/features/chat/services/chatClient";
import type { ChatState, SpokenTurn, TurnEvent } from "@/features/chat/types/chat";

/** 답이 끝났다는 사건 없이 스트림이 끊겼을 때의 안내 코드. */
const STREAM_INTERRUPTED_CODE = "stream_interrupted";

const INITIAL_STATE: ChatState = {
  phase: "loading",
  conversationId: null,
  messages: [],
  pendingText: null,
  isPendingSpoken: false,
  draftAnswer: "",
  noticeCode: null,
};

/**
 * 정한 시간만큼 기다립니다.
 * @param {number} delayMs - 기다릴 시간(밀리초)
 * @returns {Promise<void>} 시간이 지나면 끝나는 약속
 */
function waitFor(delayMs: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, delayMs);
  });
}

/** 말로 시작한 턴을 대화 판에 이어 주는 값. */
export type SpokenTurnFeed = {
  /** 말로 시작한 턴의 지금 모습. 없으면 null */
  turn: SpokenTurn | null;
  /** 프라이데이의 말하기와 답 만들기를 멈춥니다. */
  stop: () => void;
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
 * @param {SpokenTurnFeed} spoken - 말로 시작한 턴과 그것을 멈추는 함수
 * @returns {ConversationView} 상태, 보내기, 정지, 새 대화
 */
export function useConversation(spoken: SpokenTurnFeed): ConversationView {
  const [state, setState] = useState<ChatState>(INITIAL_STATE);
  // 기록된 메시지로 이미 바꿔 넣은, 말로 시작한 턴.
  const [settledSpokenKey, setSettledSpokenKey] = useState<string | null>(null);
  const turnAbortRef = useRef<AbortController | null>(null);
  const { turn: spokenTurn, stop: stopSpoken } = spoken;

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
    // 백엔드가 턴을 멈추고 저장을 마칠 때까지는 답하는 중이라고 하므로, 그동안은 다시 읽습니다.
    const loaded = await loadSettledMessages({
      load: () => requestMessages(conversationId),
      wait: waitFor,
    });
    setState((previous) => ({
      ...previous,
      phase: "idle",
      messages: loaded.ok ? loaded.value.messages : previous.messages,
      pendingText: null,
      isPendingSpoken: false,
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

  const currentConversationId = state.conversationId;

  // 말로 시작한 턴: 그 턴의 대화가 열려 있지 않으면 열고, 턴이 끝나면 기록된 메시지를 다시 읽습니다.
  useEffect(() => {
    if (spokenTurn === null) {
      return;
    }
    const isDone = spokenTurn.phase === "done";
    const isOtherConversation = currentConversationId !== spokenTurn.conversationId;
    if (!isDone && !isOtherConversation) {
      return;
    }
    const abortController = new AbortController();

    const follow = async (): Promise<void> => {
      const loaded = await requestMessages(spokenTurn.conversationId, abortController.signal);
      if (abortController.signal.aborted) {
        return;
      }
      setState((previous) => {
        // 글로 묻고 답을 받는 중이면 그 턴을 그대로 둡니다.
        if (previous.phase !== "idle" || !loaded.ok) {
          return previous;
        }
        return {
          ...previous,
          conversationId: loaded.value.conversation.id,
          messages: loaded.value.messages,
          noticeCode: null,
        };
      });
      if (isDone) {
        setSettledSpokenKey(spokenTurnKey(spokenTurn));
      }
    };

    void follow();
    return () => abortController.abort();
  }, [spokenTurn, currentConversationId]);

  const isSpokenShown = isSpokenTurnShown(state, spokenTurn, settledSpokenKey);
  const shownState = isSpokenShown ? showSpokenTurn(state, spokenTurn) : state;
  const isBusy = shownState.phase !== "idle";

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
        isPendingSpoken: false,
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
    // 말로 시작한 턴은 이 화면의 연결이 아니므로, 백엔드에 멈추라고 알립니다.
    if (isSpokenShown) {
      stopSpoken();
      return;
    }
    turnAbortRef.current?.abort();
  }, [isSpokenShown, stopSpoken]);

  const startNew = useCallback(() => {
    if (isSpokenShown) {
      return;
    }
    setState((previous) => {
      if (previous.phase !== "idle") {
        return previous;
      }
      return { ...INITIAL_STATE, phase: "idle" };
    });
  }, [isSpokenShown]);

  return { state: shownState, isBusy, send, stop, startNew };
}
