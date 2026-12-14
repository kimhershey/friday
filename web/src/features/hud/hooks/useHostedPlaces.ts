/**
 * @file useHostedPlaces.ts
 * @description 판마다 따로 띄운 창을 옮긴 자리를 기억하고, 처음 자리로 되돌리는 훅입니다(UX-02).
 * @module features/hud/hooks/useHostedPlaces
 *
 * 창을 끌어 옮기는 것은 창을 띄운 쪽(호스트 에이전트)이 하고, 놓은 자리를 이 화면에 알려 줍니다.
 * 이 화면은 그 자리를 백엔드에 적어 두고, 다음에 뜰 때 그 자리를 창을 띄운 쪽에 다시 알립니다.
 * 창마다 이 훅을 따로 쓰므로, 한 창이 기억했거나 되돌린 것을 다른 창에도 알립니다.
 */

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useBusNews } from "@/common/hooks/useWindowBus";
import { HOST_EVENT, parseWindowMoved, type HostPlace } from "@/common/lib/hostWindow";
import { WINDOW_PLACES_TOPIC, getWindowBus } from "@/common/lib/windowBus";
import { isPlacedWindowName, parseWindowPlace } from "@/features/hud/lib/windowPositions";
import {
  requestResetWindowPositions,
  requestSaveWindowPlace,
  requestWindowPlaces,
} from "@/features/hud/services/windowPositionsClient";
import type {
  HostedPlaces,
  WindowPlacesControl,
  WindowPlacesMap,
} from "@/features/hud/types/windowPositions";

/** 다른 창에 알리는 소식: 창 하나의 자리를 기억했거나, 모두 처음 자리로 되돌렸습니다. */
type PlacesNews = { type: "saved"; name: string; place: HostPlace } | { type: "reset" };

/**
 * 다른 창이 알린 자리의 소식을 읽습니다.
 * @param {unknown} value - 받은 값
 * @returns {PlacesNews | null} 읽은 소식. 모양이 다르면 null
 */
function parsePlacesNews(value: unknown): PlacesNews | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const news = value as Record<string, unknown>;
  if (news.type === "reset") {
    return { type: "reset" };
  }
  const place = parseWindowPlace(news.place);
  const isSaved = news.type === "saved" && typeof news.name === "string" && place !== null;
  if (!isSaved || !isPlacedWindowName(news.name as string)) {
    return null;
  }
  return { type: "saved", name: news.name as string, place };
}

/**
 * 따로 띄운 창을 옮긴 자리와 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {HostedPlaces} 기억해 둔 자리, 가져왔는지, 설정 창에 넘길 동작
 */
export function useHostedPlaces(): HostedPlaces {
  const [places, setPlaces] = useState<WindowPlacesMap>({});
  const [isLoaded, setIsLoaded] = useState(false);
  const [isResetting, setIsResetting] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 가져오는 사이에 창을 옮겼으면, 늦게 온 답이 그 자리를 덮지 않게 합니다.
  const hasChangedRef = useRef(false);

  // 창이 뜰 때 한 번 가져옵니다. 가져오지 못하면 창은 처음 자리에 뜹니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestWindowPlaces();
      if (!isMountedRef.current) {
        return;
      }
      if (result.ok && !hasChangedRef.current) {
        setPlaces(result.value);
      }
      setIsLoaded(true);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // 창을 띄운 쪽이 창을 옮겼다고 알리면, 화면에 바로 입히고 백엔드에 적어 둡니다.
  useEffect(() => {
    const onHostEvent = (event: Event): void => {
      const moved = parseWindowMoved((event as CustomEvent<unknown>).detail);
      if (moved === null || !isPlacedWindowName(moved.name)) {
        return;
      }
      hasChangedRef.current = true;
      setPlaces((current) => ({ ...current, [moved.name]: moved.place }));
      void requestSaveWindowPlace(moved.name, moved.place);
      const news: PlacesNews = { type: "saved", name: moved.name, place: moved.place };
      getWindowBus().send(WINDOW_PLACES_TOPIC, news);
    };
    window.addEventListener(HOST_EVENT, onHostEvent);
    return () => window.removeEventListener(HOST_EVENT, onHostEvent);
  }, []);

  // 다른 창이 기억했거나 되돌린 것을 이 창의 값에도 입힙니다. 이 창이 보낸 소식도 여기로 돌아옵니다.
  const receiveNews = useCallback((value: unknown): void => {
    const news = parsePlacesNews(value);
    if (news === null) {
      return;
    }
    hasChangedRef.current = true;
    if (news.type === "reset") {
      setPlaces({});
      return;
    }
    setPlaces((current) => ({ ...current, [news.name]: news.place }));
  }, []);
  useBusNews(WINDOW_PLACES_TOPIC, receiveNews);

  const reset = useCallback((): void => {
    const run = async (): Promise<void> => {
      setIsResetting(true);
      // 한 화면 안의 자리와 따로 띄운 창의 자리를 함께 지웁니다.
      const result = await requestResetWindowPositions();
      if (!isMountedRef.current) {
        return;
      }
      setIsResetting(false);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      const news: PlacesNews = { type: "reset" };
      getWindowBus().send(WINDOW_PLACES_TOPIC, news);
    };
    void run();
  }, []);

  const placeOf = useCallback((name: string): HostPlace | null => places[name] ?? null, [places]);

  const control = useMemo<WindowPlacesControl>(
    () => ({
      hasMoved: Object.keys(places).length > 0,
      isResetting,
      noticeCode,
      reset,
    }),
    [places, isResetting, noticeCode, reset],
  );

  return { isLoaded, placeOf, control };
}
