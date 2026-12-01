/**
 * @file memoryServer.ts
 * @description 웹 서버 쪽에서 백엔드의 기억 API(IF-02)를 부릅니다.
 * @module features/memory/services/memoryServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const MEMORIES_PATH = "/memories";
const SETTINGS_PATH = `${MEMORIES_PATH}/settings`;

/**
 * 기억을 새로 넣은 것부터 모두 묻습니다.
 * @returns {Promise<BackendResult>} 기억 목록과 건수
 */
export function fetchMemories(): Promise<BackendResult> {
  return requestBackendJson("GET", MEMORIES_PATH);
}

/**
 * 사용자가 직접 적은 기억을 넣습니다. 같은 기억이 있으면 백엔드가 거절합니다.
 * @param {Record<string, unknown>} body - 기억의 글
 * @returns {Promise<BackendResult>} 넣은 기억
 */
export function createMemory(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("POST", MEMORIES_PATH, { body });
}

/**
 * 기억의 글을 고치거나, 확인을 기다리던 기억을 쓰기로 합니다.
 * @param {string} memoryId - 확인된 기억 번호
 * @param {Record<string, unknown>} body - 고칠 글 또는 신뢰 구분
 * @returns {Promise<BackendResult>} 바뀐 기억
 */
export function updateMemory(
  memoryId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PATCH", `${MEMORIES_PATH}/${memoryId}`, { body });
}

/**
 * 기억 한 건을 지웁니다.
 * @param {string} memoryId - 확인된 기억 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function deleteMemory(memoryId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${MEMORIES_PATH}/${memoryId}`);
}

/**
 * 기억 설정(자동으로 기억하기, 대답에 쓰기)을 묻습니다.
 * @returns {Promise<BackendResult>} 기억 설정
 */
export function fetchMemorySettings(): Promise<BackendResult> {
  return requestBackendJson("GET", SETTINGS_PATH);
}

/**
 * 기억 설정에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} body - 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 기억 설정
 */
export function saveMemorySettings(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", SETTINGS_PATH, { body });
}
