/**
 * @file sample.test.ts
 * @description 학습 표본을 읽고, 탭과 점수의 모습을 계산하고, 질의를 만드는 함수를 확인합니다.
 * @module features/feedback/lib/sample.test
 */

import { describe, expect, it } from "vitest";

import {
  parseCollection,
  parseSampleBoard,
  parseTrainingSample,
} from "@/features/feedback/lib/sampleParse";
import { buildSampleQuery, sanitizeSampleQuery } from "@/features/feedback/lib/sampleQuery";
import {
  countOfTab,
  formatSampleDay,
  formatSampleTime,
  formatScore,
  pickSample,
  ratingMarkOf,
  scoreToneOf,
  statusesOfTab,
} from "@/features/feedback/lib/sampleView";
import type { TrainingSample } from "@/features/feedback/types/sample";

const RAW_SAMPLE = {
  id: "s-1",
  message_id: "m-1",
  conversation_id: "c-1",
  status: "candidate",
  decided_by: "auto",
  score: 0,
  origin: "user_rating",
  kind: "rating",
  question: "수도는",
  answer: "부산입니다",
  corrected_text: null,
  reason_tags: ["wrong_fact", "unknown_tag"],
  needs_review: false,
  can_confirm: false,
  exclusion_reason: null,
  answered_at: "2026-12-03T05:02:00Z",
  updated_at: "2026-12-03T05:03:00Z",
};

const COUNTS = { candidate: 3, confirmed: 5, excluded: 2, eval: 1 };

/** 화면용 표본을 만듭니다. */
function sample(overrides: Partial<TrainingSample> = {}): TrainingSample {
  return {
    id: "s-1",
    status: "candidate",
    score: 1,
    origin: "user_rating",
    kind: "rating",
    question: "질문",
    answer: "답",
    correctedText: null,
    reasonTags: [],
    needsReview: false,
    canConfirm: true,
    exclusionReason: null,
    answeredAt: "2026-12-03T05:02:00Z",
    updatedAt: "2026-12-03T05:03:00Z",
    ...overrides,
  };
}

describe("parseTrainingSample", () => {
  it("표본을 읽고 모르는 이유 태그는 버린다", () => {
    const parsed = parseTrainingSample(RAW_SAMPLE);

    expect(parsed).toMatchObject({
      id: "s-1",
      status: "candidate",
      score: 0,
      question: "수도는",
      answer: "부산입니다",
      correctedText: null,
      reasonTags: ["wrong_fact"],
      canConfirm: false,
      exclusionReason: null,
    });
  });

  it("고친 답과 제외한 까닭을 읽는다", () => {
    const parsed = parseTrainingSample({
      ...RAW_SAMPLE,
      status: "excluded",
      kind: "correction",
      corrected_text: "서울입니다",
      exclusion_reason: "duplicate",
    });

    expect(parsed?.correctedText).toBe("서울입니다");
    expect(parsed?.exclusionReason).toBe("duplicate");
  });

  it.each([
    ["모르는 상태", { status: "kept" }],
    ["모르는 출처", { origin: "someone" }],
    ["모르는 종류", { kind: "withdrawal" }],
    ["숫자가 아닌 점수", { score: "1" }],
    ["글이 아닌 질문", { question: null }],
    ["시각이 없음", { answered_at: undefined }],
  ])("%s는 받지 않는다", (_name, overrides) => {
    expect(parseTrainingSample({ ...RAW_SAMPLE, ...overrides })).toBeNull();
  });
});

describe("parseSampleBoard", () => {
  it("표본과 상태마다의 수를 읽는다", () => {
    const board = parseSampleBoard({ items: [RAW_SAMPLE], counts: COUNTS });

    expect(board?.items).toHaveLength(1);
    expect(board?.counts).toEqual(COUNTS);
  });

  it("표본 하나라도 모양이 다르면 전체를 받지 않는다", () => {
    expect(parseSampleBoard({ items: [RAW_SAMPLE, {}], counts: COUNTS })).toBeNull();
  });

  it("수가 빠져 있으면 받지 않는다", () => {
    expect(parseSampleBoard({ items: [], counts: { candidate: 1 } })).toBeNull();
    expect(parseSampleBoard({ items: [] })).toBeNull();
  });
});

describe("parseCollection", () => {
  it("모으는 중인지를 읽는다", () => {
    expect(parseCollection({ collection: false })).toBe(false);
    expect(parseCollection({ collection: "yes" })).toBeNull();
    expect(parseCollection(null)).toBeNull();
  });
});

describe("탭", () => {
  it("평가 문항으로 보낸 것은 제외 탭에 함께 둔다", () => {
    expect(statusesOfTab("candidate")).toEqual(["candidate"]);
    expect(statusesOfTab("excluded")).toEqual(["excluded", "eval"]);
    expect(countOfTab(COUNTS, "confirmed")).toBe(5);
    expect(countOfTab(COUNTS, "excluded")).toBe(3);
  });

  it("탭의 질의에 그 탭의 상태를 모두 넣는다", () => {
    expect(buildSampleQuery("excluded")).toBe("status=excluded&status=eval&limit=100");
  });

  it("웹 서버는 아는 상태만 넘기고, 건수는 스스로 정한다", () => {
    const received = new URLSearchParams("status=confirmed&limit=9999&offset=3");

    expect(sanitizeSampleQuery(received)).toBe("status=confirmed&limit=100");
    expect(sanitizeSampleQuery(new URLSearchParams("status=all"))).toBeNull();
    expect(sanitizeSampleQuery(new URLSearchParams(""))).toBe("limit=100");
  });
});

describe("평가의 모습", () => {
  it("고친 답, 자동 신호, 채점 모델, 직접 준 점수를 가른다", () => {
    expect(ratingMarkOf(sample({ kind: "correction" }))).toBe("corrected");
    expect(ratingMarkOf(sample({ origin: "auto_signal" }))).toBe("auto");
    expect(ratingMarkOf(sample({ origin: "judge" }))).toBe("judge");
    expect(ratingMarkOf(sample({ origin: "user_score", score: 0.8 }))).toBe("scored");
  });

  it("사용자의 평가는 점수로 좋음과 나쁨을 가른다", () => {
    expect(ratingMarkOf(sample({ score: 1 }))).toBe("good");
    expect(ratingMarkOf(sample({ score: 0 }))).toBe("bad");
  });

  it("점수의 색은 0.7과 0.4에서 갈린다", () => {
    expect(scoreToneOf(0.7)).toBe("high");
    expect(scoreToneOf(0.69)).toBe("middle");
    expect(scoreToneOf(0.4)).toBe("middle");
    expect(scoreToneOf(0.39)).toBe("low");
  });

  it("점수는 소수 둘째 자리까지 적는다", () => {
    expect(formatScore(0.857)).toBe("0.86");
    expect(formatScore(1)).toBe("1.00");
  });

  it("읽을 수 없는 시각은 빈 글로 둔다", () => {
    expect(formatSampleDay("어제")).toBe("");
    expect(formatSampleTime("어제")).toBe("");
    expect(formatSampleDay("2026-12-03T12:00:00")).toBe("12-03");
    expect(formatSampleTime("2026-12-03T09:05:00")).toBe("12-03 09:05");
  });
});

describe("pickSample", () => {
  const items = [sample({ id: "a" }), sample({ id: "b" })];

  it("고른 표본이 있으면 그것을, 없으면 첫 표본을 준다", () => {
    expect(pickSample(items, "b")?.id).toBe("b");
    expect(pickSample(items, null)?.id).toBe("a");
    expect(pickSample(items, "gone")?.id).toBe("a");
    expect(pickSample([], "a")).toBeNull();
  });
});
