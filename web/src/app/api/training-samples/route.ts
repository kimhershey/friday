/**
 * @file route.ts
 * @description GET /api/training-samples — 고른 상태의 학습 표본과 상태마다의 수를 알립니다. 학습 데이터 창이 부릅니다.
 * @module app/api/training-samples/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, withLocalApi } from "@/common/server/localApi";
import { sanitizeSampleQuery } from "@/features/feedback/lib/sampleQuery";
import { fetchTrainingSamples } from "@/features/feedback/services/sampleServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 표본을 가장 나중에 바뀐 것부터 답합니다. 아는 상태만 백엔드로 넘깁니다.
 * @returns {Promise<Response>} 표본 목록과 수
 */
export const GET = withLocalApi(async (request) => {
  const query = sanitizeSampleQuery(new URL(request.url).searchParams);
  if (query === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await fetchTrainingSamples(query), getServerStrings());
});
