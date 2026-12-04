/**
 * @file models.test.ts
 * @description 모델 창의 답 읽기(modelsParse)와 보여 줄 값의 계산(modelsView)을 확인합니다.
 * @module features/models/lib/models.test
 */

import { describe, expect, it } from "vitest";

import { parseModelList, parseSlotBoard, parseUploadTicket } from "@/features/models/lib/modelsParse";
import {
  assignmentsOf,
  baseCandidates,
  baseNameOfFile,
  baseOf,
  budgetPercent,
  candidatesFor,
  formatFileSize,
  formatGigabytes,
  formatOfFile,
  isImporting,
  isSameAssignments,
  needsBaseModel,
} from "@/features/models/lib/modelsView";
import type { ModelItem, SlotBoard } from "@/features/models/types/models";

const MODEL_JSON = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "gemma-4-31b",
  version: "",
  kind: "chat",
  model_format: "gguf",
  quantization: "Q4_K_M",
  size_bytes: 19_756_849_152,
  status: "verifying",
  status_detail: null,
  import_progress: { job_id: "j", step: "trial_load", step_number: 5, step_count: 7, cancel_requested: false },
  in_use: [{ operating_mode: "normal", slot: "chat_main" }],
};

const BOARD_JSON = {
  operating_mode: "normal",
  saved: true,
  total_mb: 32768,
  budget_mb: 28672,
  used_mb: 22630,
  remaining_mb: 6042,
  over_mb: 0,
  within_budget: true,
  slots: [
    { name: "chat_main", kinds: ["chat"], uses_gpu: true, shares_with: null, model_id: MODEL_JSON.id, memory_mb: 22630 },
    { name: "chat_fast", kinds: ["chat"], uses_gpu: true, shares_with: "chat_main", model_id: null, memory_mb: 0 },
    { name: "wake_word", kinds: ["wake_word"], uses_gpu: false, shares_with: null, model_id: null, memory_mb: 0 },
  ],
};

/**
 * 시험용 모델을 만듭니다.
 * @param {Partial<ModelItem>} overrides - 바꿀 값
 * @returns {ModelItem} 모델
 */
function buildModel(overrides: Partial<ModelItem> = {}): ModelItem {
  return {
    id: "m1",
    name: "model",
    kind: "chat",
    modelFormat: "gguf",
    quantization: null,
    sizeBytes: null,
    status: "available",
    statusDetail: null,
    importProgress: null,
    isInUse: false,
    baseModelId: null,
    ...overrides,
  };
}

describe("parseModelList", () => {
  it("모델의 상태, 진행, 꽂힌 자리를 읽는다", () => {
    const models = parseModelList({ items: [MODEL_JSON] });

    expect(models).toEqual([
      {
        id: MODEL_JSON.id,
        name: "gemma-4-31b",
        kind: "chat",
        modelFormat: "gguf",
        quantization: "Q4_K_M",
        sizeBytes: 19_756_849_152,
        status: "verifying",
        statusDetail: null,
        importProgress: { stepNumber: 5, stepCount: 7, cancelRequested: false },
        isInUse: true,
        baseModelId: null,
      },
    ]);
  });

  it("어댑터의 바탕 모델을 읽는다", () => {
    const adapter = { ...MODEL_JSON, kind: "adapter", base_model_id: "base-1" };

    expect(parseModelList({ items: [adapter] })?.[0]?.baseModelId).toBe("base-1");
  });

  it("모르는 종류나 상태가 있으면 받지 않는다", () => {
    expect(parseModelList({ items: [{ ...MODEL_JSON, status: "ready" }] })).toBeNull();
    expect(parseModelList({ items: [{ ...MODEL_JSON, kind: "image" }] })).toBeNull();
    expect(parseModelList({ models: [] })).toBeNull();
  });
});

describe("parseSlotBoard", () => {
  it("자리 배정과 메모리 셈을 읽는다", () => {
    const board = parseSlotBoard(BOARD_JSON);

    expect(board?.budgetMb).toBe(28672);
    expect(board?.isWithinBudget).toBe(true);
    expect(board?.slots[1]).toEqual({
      name: "chat_fast",
      kinds: ["chat"],
      usesGpu: true,
      sharesWith: "chat_main",
      modelId: null,
      memoryMb: 0,
    });
  });

  it("셈이 빠진 답은 받지 않는다", () => {
    expect(parseSlotBoard({ ...BOARD_JSON, used_mb: undefined })).toBeNull();
  });
});

describe("parseUploadTicket", () => {
  it("올릴 주소와 표를 읽고, 하나라도 없으면 받지 않는다", () => {
    const body = { model: MODEL_JSON, upload_url: "http://127.0.0.1:8100/uploads/models/x", token: "t" };

    expect(parseUploadTicket(body)).toEqual({ modelId: MODEL_JSON.id, uploadUrl: body.upload_url, token: "t" });
    expect(parseUploadTicket({ ...body, token: undefined })).toBeNull();
  });
});

describe("modelsView", () => {
  const board = parseSlotBoard(BOARD_JSON) as SlotBoard;

  it("메모리와 파일 크기를 읽기 쉽게 적는다", () => {
    expect(formatGigabytes(22630)).toBe("22.1");
    expect(formatGigabytes(0)).toBe("0");
    expect(formatFileSize(19_756_849_152)).toBe("18.4GB");
    expect(formatFileSize(40 * 1024 * 1024)).toBe("40MB");
    expect(formatFileSize(null)).toBe("-");
  });

  it("예산 가운데 쓴 양을 0에서 100 사이로 셈한다", () => {
    expect(budgetPercent(board)).toBe(79);
    expect(budgetPercent({ ...board, usedMb: 40000 })).toBe(100);
    expect(budgetPercent({ ...board, budgetMb: 0, usedMb: 0 })).toBe(0);
  });

  it("자리에는 사용 가능하고 종류가 맞는 모델만 고를 수 있다", () => {
    const models = [
      buildModel({ id: "a" }),
      buildModel({ id: "b", status: "verifying" }),
      buildModel({ id: "c", kind: "stt" }),
      buildModel({ id: "d", status: "archived" }),
    ];

    const candidates = candidatesFor(board.slots[0], models);

    expect(candidates.map((model) => model.id)).toEqual(["a"]);
  });

  it("어댑터는 바탕 모델을 쓸 수 있을 때만 대화 자리에 꽂는다", () => {
    const models = [
      buildModel({ id: "base" }),
      buildModel({ id: "old-base", status: "archived" }),
      buildModel({ id: "lora", kind: "adapter", baseModelId: "base" }),
      buildModel({ id: "lora-of-archived", kind: "adapter", baseModelId: "old-base" }),
      buildModel({ id: "lora-without-base", kind: "adapter" }),
      buildModel({ id: "lora-peft", kind: "adapter", modelFormat: "safetensors", baseModelId: "base" }),
    ];

    const chatCandidates = candidatesFor(board.slots[0], models);
    const wakeWordCandidates = candidatesFor(board.slots[2], models);

    expect(chatCandidates.map((model) => model.id)).toEqual(["base", "lora"]);
    expect(wakeWordCandidates).toEqual([]);
    expect(baseOf(models[2], models)?.id).toBe("base");
    expect(baseOf(models[0], models)).toBeNull();
  });

  it("바탕 모델은 사용 가능한 GGUF 대화 모델에서만 고른다", () => {
    const models = [
      buildModel({ id: "chat" }),
      buildModel({ id: "archived", status: "archived" }),
      buildModel({ id: "stt", kind: "stt" }),
      buildModel({ id: "safetensors", modelFormat: "safetensors" }),
      buildModel({ id: "lora", kind: "adapter", baseModelId: "chat" }),
    ];

    expect(baseCandidates(models).map((model) => model.id)).toEqual(["chat"]);
  });

  it("GGUF 어댑터를 가져올 때만 바탕 모델을 묻는다", () => {
    expect(needsBaseModel("adapter", "gguf")).toBe(true);
    // 파일을 아직 고르지 않았으면 물어 둡니다.
    expect(needsBaseModel("adapter", null)).toBe(true);
    expect(needsBaseModel("adapter", "safetensors")).toBe(false);
    expect(needsBaseModel("chat", "gguf")).toBe(false);
  });

  it("배정이 달라졌는지 가린다", () => {
    const saved = assignmentsOf(board);

    expect(saved).toEqual({ chat_main: MODEL_JSON.id, chat_fast: null, wake_word: null });
    expect(isSameAssignments(saved, { ...saved })).toBe(true);
    expect(isSameAssignments(saved, { ...saved, chat_fast: "x" })).toBe(false);
    expect(isSameAssignments(saved, { chat_main: MODEL_JSON.id })).toBe(true);
  });

  it("파일 이름에서 형식과 이름을 꺼낸다", () => {
    expect(formatOfFile("Gemma-4.Q4_K_M.GGUF")).toBe("gguf");
    expect(formatOfFile("voice.onnx")).toBe("onnx");
    expect(formatOfFile("notes.txt")).toBeNull();
    expect(baseNameOfFile("gemma-4.Q4_K_M.gguf")).toBe("gemma-4.Q4_K_M");
    expect(baseNameOfFile("model")).toBe("model");
  });

  it("받는 중과 검증 중을 가져오는 중으로 본다", () => {
    expect(isImporting(buildModel({ status: "importing" }))).toBe(true);
    expect(isImporting(buildModel({ status: "verifying" }))).toBe(true);
    expect(isImporting(buildModel({ status: "failed" }))).toBe(false);
  });
});
