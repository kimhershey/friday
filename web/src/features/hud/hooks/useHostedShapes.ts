/**
 * @file useHostedShapes.ts
 * @description 판마다 따로 띄운 창을 접었는지와 끌어서 바꾼 크기를 기억하는 훅입니다(UX-02).
 * @module features/hud/hooks/useHostedShapes
 *
 * 창마다 이 훅을 따로 쓰므로, 한 창이 바꾼 모양을 다른 창에도 알립니다(설정 창이 "처음 자리로"를 켤지 정함).
 * 설정 창의 "처음 자리로"는 자리와 함께 모양도 지우므로, 그 소식(창의 자리의 소식)을 들으면 모양도 처음으로 되돌립니다.
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useBusNews } from "@/common/hooks/useWindowBus";
import type { FrameSize } from "@/common/lib/frameResize";
import { WINDOW_PLACES_TOPIC, WINDOW_SHAPES_TOPIC, getWindowBus } from "@/common/lib/windowBus";
import {
  DEFAULT_WINDOW_SHAPE,
  isShapedWindowName,
  parseWindowShape,
  toShapeBody,
  withShape,
} from "@/features/hud/lib/windowShapes";
import {
  requestSaveWindowShape,
  requestWindowShapes,
} from "@/features/hud/services/windowPositionsClient";
import type {
  HostedShapes,
  WindowShape,
  WindowShapesMap,
} from "@/features/hud/types/windowShapes";

/**
 * 받은 소식이 "모두 처음 자리로"인지 확인합니다.
 * @param {unknown} value - 창의 자리의 소식
 * @returns {boolean} 되돌렸다는 소식이면 true
 */
function isResetNews(value: unknown): boolean {
  return typeof value === "object" && value !== null && (value as { type?: unknown }).type === "reset";
}

/**
 * 다른 창이 알린 모양의 소식을 읽습니다. 소식의 모양은 백엔드에 보내는 것과 같습니다.
 * @param {unknown} value - 받은 값(`{ name, shape }`)
 * @returns {{ name: string; shape: WindowShape } | null} 읽은 소식. 모양이 다르면 null
 */
function parseShapeNews(value: unknown): { name: string; shape: WindowShape } | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const { name, shape: rawShape } = value as Record<string, unknown>;
  const shape = parseWindowShape(rawShape);
  if (typeof name !== "string" || !isShapedWindowName(name) || shape === null) {
    return null;
  }
  return { name, shape };
}

/**
 * 따로 띄운 창의 모양과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {HostedShapes} 기억해 둔 모양, 가져왔는지, 접고 크기를 바꾸는 동작
 */
export function useHostedShapes(): HostedShapes {
  const [shapes, setShapes] = useState<WindowShapesMap>({});
  const [isLoaded, setIsLoaded] = useState(false);
  const isMountedRef = useRef(true);
  // 가져오는 사이에 모양을 바꿨으면, 늦게 온 답이 그것을 덮지 않게 합니다.
  const hasChangedRef = useRef(false);
  // 저장할 때 다른 항목(접었는지, 크기)을 함께 보내려고 최신 값을 ref에도 둡니다.
  const shapesRef = useRef<WindowShapesMap>(shapes);

  // 창이 뜰 때 한 번 가져옵니다. 가져오지 못하면 창은 처음 모양으로 뜹니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestWindowShapes();
      if (!isMountedRef.current) {
        return;
      }
      if (result.ok && !hasChangedRef.current) {
        shapesRef.current = result.value;
        setShapes(result.value);
      }
      setIsLoaded(true);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // 설정 창이 모두 처음 자리로 되돌리면 모양도 처음으로 돌아갑니다(백엔드가 함께 지움).
  const receiveNews = useCallback((value: unknown): void => {
    if (!isResetNews(value)) {
      return;
    }
    hasChangedRef.current = true;
    shapesRef.current = {};
    setShapes({});
  }, []);
  useBusNews(WINDOW_PLACES_TOPIC, receiveNews);

  // 다른 창이 바꾼 모양을 이 창의 값에도 입힙니다. 이 창이 보낸 소식도 여기로 돌아옵니다.
  const receiveShapeNews = useCallback((value: unknown): void => {
    const news = parseShapeNews(value);
    if (news === null) {
      return;
    }
    hasChangedRef.current = true;
    shapesRef.current = withShape(shapesRef.current, news.name, news.shape);
    setShapes(shapesRef.current);
  }, []);
  useBusNews(WINDOW_SHAPES_TOPIC, receiveShapeNews);

  /** 창 하나의 모양을 화면에 바로 입히고 백엔드에 적어 둡니다. 적지 못해도 화면은 그대로 둡니다. */
  const change = useCallback((name: string, patch: Partial<WindowShape>): void => {
    if (!isShapedWindowName(name)) {
      return;
    }
    const next: WindowShape = { ...(shapesRef.current[name] ?? DEFAULT_WINDOW_SHAPE), ...patch };
    hasChangedRef.current = true;
    shapesRef.current = withShape(shapesRef.current, name, next);
    setShapes(shapesRef.current);
    void requestSaveWindowShape(name, next);
    getWindowBus().send(WINDOW_SHAPES_TOPIC, { name, shape: toShapeBody(next) });
  }, []);

  const setFolded = useCallback(
    (name: string, isFolded: boolean): void => change(name, { isFolded }),
    [change],
  );
  const resize = useCallback(
    (name: string, size: FrameSize): void => change(name, { size }),
    [change],
  );
  const setExpanded = useCallback(
    (name: string, isExpanded: boolean): void => change(name, { isExpanded }),
    [change],
  );
  const shapeOf = useCallback(
    (name: string): WindowShape => shapes[name] ?? DEFAULT_WINDOW_SHAPE,
    [shapes],
  );

  const hasShaped = Object.keys(shapes).length > 0;

  return { isLoaded, hasShaped, shapeOf, setFolded, resize, setExpanded };
}
