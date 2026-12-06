/**
 * @file useAnswerFeedback.ts
 * @description 대화 하나의 평가와 고친 답을 가져오고, 남기기·거두기·이유 붙이기와 기록하지 않는 대화로 정하기를 한 뒤 화면에 맞추는 훅입니다.
 * @module features/feedback/hooks/useAnswerFeedback
 */

"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { withToolReason } from "@/features/feedback/lib/correctedTool";
import {
  canTakeReasons,
  indexByMessage,
  markOf,
  toggleReason,
  withReasons,
} from "@/features/feedback/lib/feedbackView";
import {
  requestConversationFeedback,
  requestFeedbackLeave,
  requestFeedbackWithdraw,
  requestRecordingChange,
} from "@/features/feedback/services/feedbackClient";
import type {
  AnswerFeedback,
  CorrectedToolCall,
  FeedbackActions,
  FeedbackDraft,
  FeedbackRating,
  ReasonTag,
} from "@/features/feedback/types/feedback";

type LoadedFeedback = {
  /** 이 피드백을 가져온 대화. 대화가 바뀌면 앞의 것은 쓰지 않습니다. */
  conversationId: string;
  byMessage: Map<string, AnswerFeedback>;
  isCollecting: boolean;
  isRecorded: boolean;
};

export type AnswerFeedbackView = {
  /** 피드백을 모으는 중인지. 첫 답이 오기 전과 꺼 둔 동안에는 false */
  isCollecting: boolean;
  /** 이 대화를 모아도 되는지. 기록하지 않는 대화면 false */
  isRecorded: boolean;
  /** 대화를 기록하지 않는 대화로 정하거나 되돌립니다. */
  setRecorded: (isRecorded: boolean) => Promise<void>;
  /** 답에 지금 남아 있는 피드백을 찾습니다. 없으면 null */
  feedbackOf: (messageId: string) => AnswerFeedback | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  actions: FeedbackActions;
};

/**
 * 대화의 피드백과 그것을 바꾸는 동작을 돌려줍니다.
 * @param {string | null} conversationId - 보고 있는 대화. 아직 없으면 null
 * @param {number} refreshKey - 바뀌면 다시 가져옵니다. 말로 남긴 평가가 보이도록 메시지의 수를 넘깁니다.
 * @returns {AnswerFeedbackView} 피드백, 상태, 동작
 */
export function useAnswerFeedback(
  conversationId: string | null,
  refreshKey: number,
): AnswerFeedbackView {
  const [loaded, setLoaded] = useState<LoadedFeedback | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);

  // 대화가 바뀌거나 턴이 끝나면 다시 가져옵니다.
  useEffect(() => {
    if (conversationId === null) {
      return;
    }
    const abortController = new AbortController();
    const load = async (): Promise<void> => {
      const result = await requestConversationFeedback(conversationId, abortController.signal);
      if (abortController.signal.aborted || !result.ok) {
        // 평가 단추는 곁들이는 기능이라, 가져오지 못해도 대화를 막지 않고 조용히 감춥니다.
        return;
      }
      setLoaded({
        conversationId,
        byMessage: indexByMessage(result.value.items),
        isCollecting: result.value.isCollecting,
        isRecorded: result.value.isRecorded,
      });
    };
    void load();
    return () => abortController.abort();
  }, [conversationId, refreshKey]);

  // 다른 대화에서 가져온 것은 쓰지 않습니다.
  const current = loaded !== null && loaded.conversationId === conversationId ? loaded : null;

  const feedbackOf = useCallback(
    (messageId: string): AnswerFeedback | null => current?.byMessage.get(messageId) ?? null,
    [current],
  );

  /** 답 하나의 피드백을 바꾸거나(값), 지웁니다(null). */
  const applyChange = useCallback((messageId: string, feedback: AnswerFeedback | null): void => {
    setLoaded((previous) => {
      if (previous === null) {
        return previous;
      }
      const byMessage = new Map(previous.byMessage);
      if (feedback === null) {
        byMessage.delete(messageId);
      } else {
        byMessage.set(messageId, feedback);
      }
      return { ...previous, byMessage };
    });
  }, []);

  /** 피드백을 남기고 화면에 반영합니다. 남겼으면 true */
  const leave = useCallback(
    async (messageId: string, draft: FeedbackDraft): Promise<boolean> => {
      const result = await requestFeedbackLeave(messageId, draft);
      if (!result.ok) {
        setNoticeCode(result.code);
        return false;
      }
      setNoticeCode(null);
      applyChange(messageId, result.value);
      return true;
    },
    [applyChange],
  );

  const withdraw = useCallback(
    async (messageId: string): Promise<void> => {
      const result = await requestFeedbackWithdraw(messageId);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      applyChange(messageId, null);
    },
    [applyChange],
  );

  const rate = useCallback(
    async (messageId: string, rating: FeedbackRating): Promise<void> => {
      // 같은 평가를 다시 누르면 거둡니다.
      const isSameRating = markOf(feedbackOf(messageId)) === rating;
      if (isSameRating) {
        await withdraw(messageId);
        return;
      }
      await leave(messageId, { rating, reasonTags: [] });
    },
    [feedbackOf, leave, withdraw],
  );

  const correct = useCallback(
    (messageId: string, text: string, toolCall: CorrectedToolCall | null): Promise<boolean> => {
      // 나쁨에 붙여 둔 이유는 고친 답으로 넘어가도 그대로 둡니다.
      const previous = feedbackOf(messageId);
      const keepsReasons = previous !== null && canTakeReasons(markOf(previous));
      const keptTags = keepsReasons ? previous.reasonTags : [];
      // 올바른 도구 호출을 적었으면 "도구를 잘못 씀"이라는 이유도 함께 붙입니다.
      const reasonTags = withToolReason(keptTags, toolCall);
      return leave(messageId, { correctedText: text, reasonTags, correctedToolCall: toolCall });
    },
    [feedbackOf, leave],
  );

  const toggle = useCallback(
    async (messageId: string, tag: ReasonTag): Promise<void> => {
      const previous = feedbackOf(messageId);
      if (previous === null) {
        return;
      }
      const draft = withReasons(previous, toggleReason(previous.reasonTags, tag));
      if (draft === null) {
        return;
      }
      await leave(messageId, draft);
    },
    [feedbackOf, leave],
  );

  const setRecorded = useCallback(
    async (isRecorded: boolean): Promise<void> => {
      if (conversationId === null) {
        return;
      }
      const result = await requestRecordingChange(conversationId, isRecorded);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setLoaded((previous) => {
        const isSameConversation = previous !== null && previous.conversationId === conversationId;
        return isSameConversation ? { ...previous, isRecorded } : previous;
      });
    },
    [conversationId],
  );

  const actions = useMemo<FeedbackActions>(
    () => ({ rate, correct, withdraw, toggleReason: toggle }),
    [rate, correct, withdraw, toggle],
  );

  return {
    isCollecting: current?.isCollecting ?? false,
    isRecorded: current?.isRecorded ?? true,
    setRecorded,
    feedbackOf,
    noticeCode,
    actions,
  };
}
