/**
 * @file sources.ts
 * @description 답을 만들 때 찾아본 웹 자료(출처)를 읽고, 화면에 적을 사이트 이름을 뽑습니다(WB-01).
 * @module features/chat/lib/sources
 */

import { isRecord } from "@/common/lib/apiError";
import type { SourceLink } from "@/features/chat/types/chat";

/** 링크로 걸어도 되는 주소의 종류. 그 밖의 주소(javascript: 등)는 버립니다. */
const WEB_PROTOCOLS = ["http:", "https:"];
const WWW_PREFIX = "www.";

/**
 * 주소를 풀어 봅니다.
 * @param {string} url - 주소
 * @returns {URL | null} 풀어 낸 주소. 주소가 아니면 null
 */
function toUrl(url: string): URL | null {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

/**
 * 주소에서 화면에 적을 사이트 이름을 뽑습니다.
 * @param {string} url - 자료의 주소
 * @returns {string} "www."을 뗀 사이트 이름. 주소가 아니면 받은 글 그대로
 */
export function sourceHost(url: string): string {
  const parsed = toUrl(url);
  if (parsed === null) {
    return url;
  }
  const host = parsed.hostname;
  if (host.startsWith(WWW_PREFIX)) {
    return host.slice(WWW_PREFIX.length);
  }
  return host;
}

/**
 * 백엔드가 준 출처 목록을 읽습니다.
 * @param {unknown} data - 출처 목록의 JSON
 * @returns {SourceLink[]} 읽은 출처. 웹 주소가 아니거나 모양이 다른 것은 뺍니다.
 */
export function parseSources(data: unknown): SourceLink[] {
  if (!Array.isArray(data)) {
    return [];
  }
  const sources: SourceLink[] = [];
  for (const item of data) {
    if (!isRecord(item) || typeof item.title !== "string" || typeof item.url !== "string") {
      continue;
    }
    // 웹 주소만 링크로 겁니다.
    const parsed = toUrl(item.url);
    if (parsed === null || !WEB_PROTOCOLS.includes(parsed.protocol)) {
      continue;
    }
    sources.push({ title: item.title, url: item.url });
  }
  return sources;
}
