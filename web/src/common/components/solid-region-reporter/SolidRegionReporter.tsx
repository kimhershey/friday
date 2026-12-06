/**
 * @file SolidRegionReporter.tsx
 * @description 호스트 에이전트의 창 안에 그리는 화면에 두어, 입력을 받는 자리를 창을 띄운 쪽에 알립니다(UI-15).
 * @module common/components/solid-region-reporter/SolidRegionReporter
 *
 * 아무것도 그리지 않습니다. 판, 기능 창처럼 입력을 받는 자리의 뿌리에는 `data-solid`를 붙여 둡니다.
 */

"use client";

import type { ReactNode } from "react";

import { useSolidRegionReport } from "@/common/hooks/useSolidRegionReport";

/**
 * 입력을 받는 자리를 알리는 일만 합니다.
 * @returns {ReactNode} 아무것도 그리지 않습니다.
 */
export function SolidRegionReporter(): ReactNode {
  useSolidRegionReport(true);
  return null;
}
