/**
 * @file useWindowBus.ts
 * @description 저마다 작은 창에 그린 판과 기능 창이 서로 알리는 소식과 상태를 컴포넌트에서 쓰는 훅입니다(UX-01~03).
 * @module common/hooks/useWindowBus
 */

"use client";

import { useEffect, useRef, useState } from "react";

import { getWindowBus } from "@/common/lib/windowBus";

/**
 * 다른 창이 주인인 상태의 지금 값을 듣습니다.
 * @param {string} topic - 상태의 이름
 * @param {(value: unknown) => T | null} parse - 모양을 확인해 읽는 함수. 그릴 때마다 바뀌지 않는 함수여야 합니다.
 * @returns {T | null} 마지막으로 들은 값. 아직 듣지 못했거나 모양이 다르면 null
 */
export function useBusState<T>(topic: string, parse: (value: unknown) => T | null): T | null {
  const [value, setValue] = useState<T | null>(null);

  useEffect(() => {
    return getWindowBus().onState(topic, (raw) => setValue(parse(raw)));
  }, [topic, parse]);

  return value;
}

/**
 * 이 창이 주인인 상태의 지금 값을 다른 창에 알립니다. 값이 바뀔 때마다 다시 알립니다.
 * @param {string} topic - 상태의 이름
 * @param {unknown} value - 지금 값. JSON으로 적을 수 있어야 합니다.
 * @returns {void}
 */
export function usePublishedState(topic: string, value: unknown): void {
  // 내용이 같으면 다시 알리지 않도록 글로 바꿔 견줍니다.
  const serialized = JSON.stringify(value);

  useEffect(() => {
    getWindowBus().setState(topic, JSON.parse(serialized));
  }, [topic, serialized]);
}

/**
 * 다른 창이 보낸 소식을 듣습니다.
 * @param {string} topic - 소식의 이름
 * @param {(value: unknown) => void} onNews - 소식을 받았을 때. 바뀌어도 최신 함수를 부릅니다.
 * @returns {void}
 */
export function useBusNews(topic: string, onNews: (value: unknown) => void): void {
  const onNewsRef = useRef(onNews);

  useEffect(() => {
    onNewsRef.current = onNews;
  }, [onNews]);

  useEffect(() => {
    return getWindowBus().on(topic, (value) => onNewsRef.current(value));
  }, [topic]);
}
