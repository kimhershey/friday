/**
 * @file feedback.test.ts
 * @description 피드백의 읽기와 화면용 계산을 확인합니다.
 * @module features/feedback/lib/feedback.test
 */

import { describe, expect, it } from "vitest";

import { parseAnswerFeedback, parseFeedbackBoard } from "@/features/feedback/lib/feedbackParse";
import {
  canTakeReasons,
  indexByMessage,
  markOf,
  toggleReason,
  withReasons,
} from "@/features/feedback/lib/feedbackView";
import { REASON_TAGS, type AnswerFeedback } from "@/features/feedback/types/feedback";
import { en } from "@/i18n/locales/en";
import { ko } from "@/i18n/locales/ko";

const RATED = {
  message_id: "m1",
  turn_index: 0,
  kind: "rating",
  score: 1,
  origin: "user_rating",
  corrected_text: null,
  reason_tags: [],
  needs_review: false,
  created_at: "2026-12-03T12:00:00Z",
};

/** 화면용 피드백 하나를 만듭니다. */
function feedback(overrides: Partial<AnswerFeedback> = {}): AnswerFeedback {
  return {
    messageId: "m1",
    kind: "rating",
    score: 1,
    correctedText: null,
    correctedToolCall: null,
    reasonTags: [],
    ...overrides,
  };
}

describe("parseAnswerFeedback", () => {
  it("reads a rating", () => {
    expect(parseAnswerFeedback(RATED)).toEqual(feedback());
  });

  it("reads a correction with its reasons and drops unknown reasons", () => {
    const data = {
      ...RATED,
      kind: "correction",
      score: 0,
      corrected_text: "서울입니다",
      reason_tags: ["wrong_fact", "made_up"],
    };

    expect(parseAnswerFeedback(data)).toEqual(
      feedback({
        kind: "correction",
        score: 0,
        correctedText: "서울입니다",
        reasonTags: ["wrong_fact"],
      }),
    );
  });

  it("reads the correct tool call left with a correction", () => {
    const toolCall = { name: "web_search", arguments: { query: "날씨" } };
    const data = {
      ...RATED,
      kind: "correction",
      score: 0,
      corrected_text: "맑습니다",
      corrected_tool_call: toolCall,
    };

    expect(parseAnswerFeedback(data)?.correctedToolCall).toEqual(toolCall);
  });

  it("refuses an unknown kind or a missing score", () => {
    expect(parseAnswerFeedback({ ...RATED, kind: "withdrawal" })).toBeNull();
    expect(parseAnswerFeedback({ ...RATED, score: "1" })).toBeNull();
    expect(parseAnswerFeedback(null)).toBeNull();
  });
});

describe("parseFeedbackBoard", () => {
  it("reads the items and whether feedback is collected", () => {
    const board = parseFeedbackBoard({ items: [RATED], collection: true, recorded: false });

    expect(board).toEqual({ items: [feedback()], isCollecting: true, isRecorded: false });
  });

  it("refuses the whole board when one item is malformed", () => {
    const malformed = { items: [RATED, { message_id: 3 }], collection: true, recorded: true };

    expect(parseFeedbackBoard(malformed)).toBeNull();
    expect(parseFeedbackBoard({ items: [RATED], collection: true })).toBeNull();
  });
});

describe("markOf", () => {
  it("tells good, bad, corrected and other scores apart", () => {
    expect(markOf(null)).toBeNull();
    expect(markOf(feedback({ score: 1 }))).toBe("good");
    expect(markOf(feedback({ score: 0 }))).toBe("bad");
    expect(markOf(feedback({ score: 0.8 }))).toBe("scored");
    expect(markOf(feedback({ kind: "correction", score: 0, correctedText: "고침" }))).toBe(
      "corrected",
    );
  });

  it("offers reasons only for bad and corrected answers", () => {
    expect(canTakeReasons("bad")).toBe(true);
    expect(canTakeReasons("corrected")).toBe(true);
    expect(canTakeReasons("good")).toBe(false);
    expect(canTakeReasons("scored")).toBe(false);
    expect(canTakeReasons(null)).toBe(false);
  });
});

describe("toggleReason", () => {
  it("adds a reason in the order of the screen and removes it again", () => {
    const added = toggleReason(["too_long"], "wrong_fact");

    expect(added).toEqual(["wrong_fact", "too_long"]);
    expect(toggleReason(added, "too_long")).toEqual(["wrong_fact"]);
  });
});

describe("withReasons", () => {
  it("keeps a bad rating or a correction and replaces only the reasons", () => {
    const corrected = feedback({ kind: "correction", score: 0, correctedText: "고침" });

    expect(withReasons(feedback({ score: 0 }), ["other"])).toEqual({
      rating: "bad",
      reasonTags: ["other"],
    });
    expect(withReasons(corrected, ["awkward"])).toEqual({
      correctedText: "고침",
      reasonTags: ["awkward"],
      correctedToolCall: null,
    });
  });

  it("keeps the correct tool call of a correction", () => {
    const toolCall = { name: "web_search", arguments: { query: "날씨" } };
    const corrected = feedback({
      kind: "correction",
      score: 0,
      correctedText: "고침",
      correctedToolCall: toolCall,
    });

    expect(withReasons(corrected, ["wrong_tool"])).toEqual({
      correctedText: "고침",
      reasonTags: ["wrong_tool"],
      correctedToolCall: toolCall,
    });
  });

  it("gives nothing for a good answer", () => {
    expect(withReasons(feedback({ score: 1 }), ["other"])).toBeNull();
  });
});

describe("indexByMessage", () => {
  it("finds feedback by the answer", () => {
    const index = indexByMessage([feedback({ messageId: "a" }), feedback({ messageId: "b" })]);

    expect(index.get("b")?.messageId).toBe("b");
    expect(index.get("c")).toBeUndefined();
  });
});

describe("feedback strings", () => {
  it("names every reason in both languages", () => {
    const expected = [...REASON_TAGS].sort();

    expect(Object.keys(ko.feedback.reasons).sort()).toEqual(expected);
    expect(Object.keys(en.feedback.reasons).sort()).toEqual(expected);
  });
});
