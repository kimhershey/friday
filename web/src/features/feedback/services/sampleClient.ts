/**
 * @file sampleClient.ts
 * @description 브라우저가 웹 서버(BFF)의 학습 표본 API와 피드백 설정 API를 부릅니다.
 * @module features/feedback/services/sampleClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseFeedbackSwitches, parseSampleBoard } from "@/features/feedback/lib/sampleParse";
import { buildSampleQuery } from "@/features/feedback/lib/sampleQuery";
import type {
  FeedbackSwitches,
  SampleBoard,
  SampleDecision,
  SampleTab,
} from "@/features/feedback/types/sample";

const SAMPLES_PATH = "/api/training-samples";
const SETTINGS_PATH = "/api/feedback/settings";

/**
 * 결정을 API의 모양으로 바꿉니다. 고친 답은 적었을 때만 넣습니다.
 * @param {SampleDecision} decision - 옮길 상태와, 있으면 고친 답
 * @returns {Record<string, unknown>} 요청의 본문
 */
function toBody(decision: SampleDecision): Record<string, unknown> {
  if (decision.correctedText === undefined) {
    return { status: decision.status };
  }
  return { status: decision.status, corrected_text: decision.correctedText };
}

/**
 * 탭 하나의 표본과 상태마다의 수를 가져옵니다.
 * @param {SampleTab} tab - 보고 있는 탭
 * @returns {Promise<ApiResult<SampleBoard>>} 표본 목록과 수 또는 오류 코드
 */
export async function requestSamples(tab: SampleTab): Promise<ApiResult<SampleBoard>> {
  const path = `${SAMPLES_PATH}?${buildSampleQuery(tab)}`;
  return parseResult(await requestJson(path), parseSampleBoard);
}

/**
 * 검토 화면의 결정을 표본에 남깁니다.
 * @param {string} sampleId - 표본의 번호
 * @param {SampleDecision} decision - 옮길 상태와, 있으면 고친 답
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestSampleDecision(
  sampleId: string,
  decision: SampleDecision,
): Promise<ApiResult<null>> {
  const path = `${SAMPLES_PATH}/${encodeURIComponent(sampleId)}`;
  const init = { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify(toBody(decision)) };
  return discardValue(await requestJson(path, init));
}

/**
 * 스위치의 바뀐 값을 API의 모양으로 바꿉니다. 적지 않은 값은 넣지 않습니다.
 * @param {Partial<FeedbackSwitches>} change - 바꿀 값
 * @returns {Record<string, boolean>} 요청의 본문
 */
function toSwitchBody(change: Partial<FeedbackSwitches>): Record<string, boolean> {
  const body: Record<string, boolean> = {};
  if (change.isCollecting !== undefined) {
    body.collection = change.isCollecting;
  }
  if (change.usesJudge !== undefined) {
    body.auto_judge = change.usesJudge;
  }
  return body;
}

/**
 * 학습 데이터 창의 스위치 값(모으는 중인지, 채점 모델을 쓰는지)을 가져옵니다.
 * @returns {Promise<ApiResult<FeedbackSwitches>>} 스위치 값 또는 오류 코드
 */
export async function requestFeedbackSwitches(): Promise<ApiResult<FeedbackSwitches>> {
  return parseResult(await requestJson(SETTINGS_PATH), parseFeedbackSwitches);
}

/**
 * 학습 데이터 창의 스위치를 바꿉니다. 적지 않은 값은 그대로 둡니다.
 * @param {Partial<FeedbackSwitches>} change - 바꿀 값
 * @returns {Promise<ApiResult<FeedbackSwitches>>} 바뀐 뒤의 스위치 값 또는 오류 코드
 */
export async function requestFeedbackSwitchSave(
  change: Partial<FeedbackSwitches>,
): Promise<ApiResult<FeedbackSwitches>> {
  const init = {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(toSwitchBody(change)),
  };
  return parseResult(await requestJson(SETTINGS_PATH, init), parseFeedbackSwitches);
}
