/**
 * @file evals.test.ts
 * @description 학습 결과물 탭의 파서와 표시 함수가 평가, 판정, 점수의 글을 맞게 만드는지 확인합니다.
 * @module features/models/lib/evals.test
 */

import { describe, expect, it } from "vitest";

import { parseBundleVersions, parseEvalBoard } from "@/features/models/lib/evalsParse";
import {
  evalPercent,
  evalStateOf,
  formatCriterion,
  formatPoints,
  formatScore,
  formatSpeed,
} from "@/features/models/lib/evalsView";
import type { EvalRun } from "@/features/models/types/evals";

const CRITERIA = { min_gain: 0.02, max_set_drop: 0.01, min_tokens_per_second: 20 };

/** 백엔드가 주는 모양의 평가 한 줄을 만듭니다. */
function runJson(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "run-1",
    status: "done",
    total: 200,
    passed: 147,
    score: 0.735,
    sets: [],
    step: null,
    progress: null,
    cancel_requested: false,
    error_code: null,
    ...overrides,
  };
}

/** 화면이 쓰는 모양의 평가 한 줄을 만듭니다. */
function run(overrides: Partial<EvalRun> = {}): EvalRun {
  return {
    id: "run-1",
    status: "running",
    score: null,
    step: null,
    progress: null,
    cancelRequested: false,
    errorCode: null,
    ...overrides,
  };
}

describe("parseEvalBoard", () => {
  it("지금 모델, 학습 결과물, 판정, 되돌리기를 읽는다", () => {
    const board = parseEvalBoard({
      baseline: { model_id: "base", name: "Gemma 4 31B", run: runJson({ score: 0.71 }), verdict: null },
      candidates: [
        {
          model_id: "new",
          name: "friday-lora-v3",
          dataset_version: "v3",
          base_model: "gemma-4-31b",
          tokens_per_second: 23,
          run: runJson(),
          verdict: {
            recommended: true,
            before: 0.71,
            after: 0.735,
            gain: 0.025,
            worst_set: { set_id: "tool_call", before: 0.72, after: 0.71, delta: -0.01 },
            blockers: [],
          },
        },
      ],
      rollback: { available: true, model_id: "old", model_name: "friday-lora-v2" },
      criteria: CRITERIA,
      is_running: false,
    });

    expect(board?.baseline?.run?.score).toBe(0.71);
    expect(board?.candidates).toHaveLength(1);
    expect(board?.candidates[0]).toMatchObject({
      modelId: "new",
      datasetVersion: "v3",
      baseModel: "gemma-4-31b",
      tokensPerSecond: 23,
      verdict: { recommended: true, gain: 0.025, worstSet: { setId: "tool_call", delta: -0.01 } },
    });
    expect(board?.rollback).toEqual({ available: true, modelName: "friday-lora-v2" });
    expect(board?.criteria).toEqual({ minGain: 0.02, maxSetDrop: 0.01, minTokensPerSecond: 20 });
  });

  it("모르는 까닭은 버리고, 모양이 다른 모델은 건너뛴다", () => {
    const board = parseEvalBoard({
      baseline: null,
      candidates: [
        { name: "번호가 없는 모델" },
        {
          model_id: "new",
          name: "friday-lora-v3",
          run: runJson({ status: "unknown" }),
          verdict: {
            recommended: false,
            before: 0.7,
            after: 0.71,
            gain: 0.01,
            worst_set: null,
            blockers: ["gain_too_small", "something_else"],
          },
        },
      ],
      rollback: null,
      criteria: CRITERIA,
      is_running: true,
    });

    expect(board?.baseline).toBeNull();
    expect(board?.candidates).toHaveLength(1);
    expect(board?.candidates[0].run).toBeNull();
    expect(board?.candidates[0].verdict?.blockers).toEqual(["gain_too_small"]);
    expect(board?.rollback).toEqual({ available: false, modelName: null });
    expect(board?.isRunning).toBe(true);
  });

  it("기준이나 목록이 없으면 읽지 않는다", () => {
    expect(parseEvalBoard({ candidates: [], rollback: {}, is_running: false })).toBeNull();
    expect(parseEvalBoard({ criteria: CRITERIA })).toBeNull();
    expect(parseEvalBoard(null)).toBeNull();
  });
});

describe("parseBundleVersions", () => {
  it("다 만든 묶음의 버전만 새것부터 읽는다", () => {
    const versions = parseBundleVersions({
      items: [
        { version: 2, status: "ready" },
        { version: 4, status: "building" },
        { version: 3, status: "ready" },
        { version: 1, status: "failed" },
      ],
    });

    expect(versions).toEqual([3, 2]);
    expect(parseBundleVersions({})).toBeNull();
  });
});

describe("evalStateOf", () => {
  it("평가의 형편을 화면의 상태로 바꾼다", () => {
    expect(evalStateOf(null)).toBe("none");
    expect(evalStateOf(run())).toBe("waiting");
    expect(evalStateOf(run({ step: "evaluate", progress: 0.4 }))).toBe("running");
    expect(evalStateOf(run({ step: "evaluate", cancelRequested: true }))).toBe("cancelling");
    expect(evalStateOf(run({ status: "done", score: 0.7 }))).toBe("done");
    expect(evalStateOf(run({ status: "failed", errorCode: "eval_cancelled" }))).toBe("failed");
  });
});

describe("점수의 글", () => {
  it("점수와 바뀐 양을 소수 한 자리로 적는다", () => {
    expect(formatScore(0.712)).toBe("71.2");
    expect(formatScore(1)).toBe("100.0");
    expect(formatPoints(0.028)).toBe("+2.8");
    expect(formatPoints(-0.006)).toBe("−0.6");
    expect(formatPoints(-0.0004)).toBe("0.0");
    expect(formatPoints(0)).toBe("0.0");
  });

  it("기준과 속도는 필요한 자리까지만 적는다", () => {
    expect(formatCriterion(0.02)).toBe("2");
    expect(formatCriterion(0.015)).toBe("1.5");
    expect(formatSpeed(23)).toBe("23");
    expect(formatSpeed(19.64)).toBe("19.6");
    expect(evalPercent(0.404)).toBe(40);
    expect(evalPercent(null)).toBe(0);
    expect(evalPercent(1.7)).toBe(100);
  });
});
