/**
 * @file stopReport.ts
 * @description 턴을 멈출 때까지 도구로 한 일(AG-03)을 읽고, 화면에 적을 줄로 나눕니다.
 * @module features/chat/lib/stopReport
 */

import { isRecord } from "@/common/lib/apiError";
import { STOP_REPORT_KINDS, type StopReport, type StopReportKind } from "@/features/chat/types/chat";

/** 멈춘 알림에 적는 줄 하나. */
export type StopReportLine = {
  kind: StopReportKind;
  /** 그 갈래에 드는 일의 이름 */
  titles: string[];
};

/**
 * 값이 글의 목록인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 글의 목록이면 true
 */
function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

/**
 * 백엔드가 준 멈춘 보고를 읽습니다.
 * @param {unknown} data - 보고의 JSON
 * @returns {StopReport | null} 읽은 보고. 모양이 다르면 null
 */
export function parseStopReport(data: unknown): StopReport | null {
  if (!isRecord(data)) {
    return null;
  }
  const { done, failed, unfinished, skipped } = data;
  const hasShape =
    isStringList(done) && isStringList(failed) && isStringList(unfinished) && isStringList(skipped);
  if (!hasShape) {
    return null;
  }
  return { done, failed, unfinished, skipped };
}

/**
 * 멈춘 보고를 화면에 적을 줄로 나눕니다. 비어 있는 갈래는 뺍니다.
 * @param {StopReport} report - 멈출 때까지 한 일
 * @returns {StopReportLine[]} 마친 일, 실패한 일, 하다가 멈춘 일, 하지 않은 일의 순서로 놓은 줄
 */
export function stopReportLines(report: StopReport): StopReportLine[] {
  const lines = STOP_REPORT_KINDS.map((kind) => ({ kind, titles: report[kind] }));
  return lines.filter((line) => line.titles.length > 0);
}
