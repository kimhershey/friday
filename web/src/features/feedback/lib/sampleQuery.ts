/**
 * @file sampleQuery.ts
 * @description 학습 표본 목록의 조건을 API의 질의로 바꾸고, 받은 질의가 올바른지 확인합니다.
 * @module features/feedback/lib/sampleQuery
 *
 * 화면은 `buildSampleQuery`로 질의를 만들고, 웹 서버는 `sanitizeSampleQuery`로 아는 상태만 골라
 * 백엔드로 넘깁니다.
 */

import { statusesOfTab } from "@/features/feedback/lib/sampleView";
import {
  SAMPLE_STATUSES,
  type SampleStatus,
  type SampleTab,
} from "@/features/feedback/types/sample";

/** 한 번에 가져오는 건수. 백엔드가 받는 한 번의 최대 건수와 같습니다. */
export const SAMPLE_PAGE_SIZE = 100;

/**
 * 탭 하나의 표본을 묻는 질의를 만듭니다.
 * @param {SampleTab} tab - 보고 있는 탭
 * @returns {string} "status=…&limit=…" 꼴의 질의
 */
export function buildSampleQuery(tab: SampleTab): string {
  const params = new URLSearchParams();
  for (const status of statusesOfTab(tab)) {
    params.append("status", status);
  }
  params.set("limit", String(SAMPLE_PAGE_SIZE));
  return params.toString();
}

/**
 * 받은 질의에서 아는 상태만 골라 백엔드로 넘길 질의를 만듭니다.
 * @param {URLSearchParams} received - 브라우저가 보낸 질의
 * @returns {string | null} 백엔드로 넘길 질의. 모르는 상태가 있으면 null
 */
export function sanitizeSampleQuery(received: URLSearchParams): string | null {
  const params = new URLSearchParams();
  for (const value of received.getAll("status")) {
    const status = SAMPLE_STATUSES.find((item): item is SampleStatus => item === value);
    if (status === undefined) {
      return null;
    }
    params.append("status", status);
  }
  params.set("limit", String(SAMPLE_PAGE_SIZE));
  return params.toString();
}
