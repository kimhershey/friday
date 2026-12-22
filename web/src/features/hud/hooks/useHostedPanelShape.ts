/**
 * @file useHostedPanelShape.ts
 * @description 따로 띄운 판 하나의 모양(접었는지, 끌어서 바꾼 크기)과, 판의 틀에 내려 줄 접는 동작을 묶는 훅입니다(UX-02).
 * @module features/hud/hooks/useHostedPanelShape
 */

"use client";

import { useCallback, useMemo } from "react";

import type { PanelFold } from "@/common/components/panel/PanelFoldContext";
import type { FrameSize } from "@/common/lib/frameResize";
import { useHostedShapes } from "@/features/hud/hooks/useHostedShapes";
import { useLocale } from "@/i18n/useLocale";

export type HostedPanelShape = {
  /** 기억해 둔 모양을 가져왔는지. 그 전에는 창을 띄우지 않습니다. */
  isLoaded: boolean;
  /** 접었거나 크기를 바꾼 창이 하나라도 있는지(다른 창 포함) */
  hasShaped: boolean;
  /** 제목 줄만 남기고 접었는지 */
  isFolded: boolean;
  /** 끌어서 바꾼 크기. 바꾼 적이 없으면 null */
  size: FrameSize | null;
  /** 넓혀 보는지. 다시 켜도 남습니다. */
  isExpanded: boolean;
  /** 넓혀 보거나 처음 크기로 되돌립니다. */
  setExpanded: (isExpanded: boolean) => void;
  /** 판의 틀(Panel)에 내려 줄 접는 동작 */
  fold: PanelFold;
  /** 끌어서 바꾼 크기를 기억합니다. */
  remember: (size: FrameSize) => void;
  /** 크기를 바꾸는 손잡이의 설명 */
  resizeLabel: string;
};

/**
 * 판 하나의 모양과 그것을 바꾸는 동작을 돌려줍니다.
 * @param {string} name - 모양을 기억하는 창의 이름
 * @returns {HostedPanelShape} 접었는지, 크기, 접는 동작, 크기를 기억하는 동작
 */
export function useHostedPanelShape(name: string): HostedPanelShape {
  const { strings } = useLocale();
  const labels = strings.hud.panel;
  const { isLoaded, hasShaped, shapeOf, setFolded, resize, setExpanded } = useHostedShapes();
  const shape = shapeOf(name);
  const { isFolded, isExpanded, size } = shape;
  const expand = useCallback(
    (next: boolean): void => setExpanded(name, next),
    [name, setExpanded],
  );

  const fold = useMemo<PanelFold>(
    () => ({
      isFolded,
      onToggle: () => setFolded(name, !isFolded),
      labels: { fold: labels.fold, unfold: labels.unfold },
    }),
    [isFolded, labels.fold, labels.unfold, name, setFolded],
  );
  const remember = useCallback(
    (next: FrameSize): void => resize(name, next),
    [name, resize],
  );

  return {
    isLoaded,
    hasShaped,
    isFolded,
    size,
    isExpanded,
    setExpanded: expand,
    fold,
    remember,
    resizeLabel: labels.resize,
  };
}
