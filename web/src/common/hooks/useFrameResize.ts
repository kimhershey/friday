/**
 * @file useFrameResize.ts
 * @description 따로 띄운 창의 오른쪽 아래 모서리를 끌거나 화살표 키로 눌러 크기를 바꾸는 훅입니다(UX-02).
 * @module common/hooks/useFrameResize
 *
 * 끄는 동안에는 이 화면에만 입혀 보고(창을 띄운 쪽이 내용의 크기를 따라 창을 맞춥니다), 손을 떼면 기억하게 합니다.
 * 마우스가 움직인 거리는 화면 좌표로 셉니다. 창을 띄운 쪽이 창을 모니터 안으로 옮겨도 거리가 달라지지 않습니다.
 */

"use client";

import {
  useCallback,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
} from "react";

import {
  clampFrameSize,
  resizeByDrag,
  resizeStepOf,
  type FrameSize,
} from "@/common/lib/frameResize";

export type FrameResizeOptions = {
  /** 가장 작은 크기 */
  min: FrameSize;
  /** 가장 큰 크기(모니터에서 쓸 수 있는 자리) */
  max: FrameSize;
  /** 바꾸기 시작할 때. 창의 자리를 붙박아 두는 데 씁니다. */
  onStart?: () => void;
  /** 바꾼 크기를 기억합니다. */
  onCommit: (size: FrameSize) => void;
};

export type FrameResizeView = {
  /** 끄는 동안 입혀 보는 크기. 끌고 있지 않으면 null */
  draft: FrameSize | null;
  /** 모서리 손잡이에 붙일 처리기 */
  gripHandlers: {
    onPointerDown: (event: PointerEvent<HTMLElement>) => void;
    onPointerMove: (event: PointerEvent<HTMLElement>) => void;
    onPointerUp: (event: PointerEvent<HTMLElement>) => void;
    onPointerCancel: (event: PointerEvent<HTMLElement>) => void;
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
  };
};

type DragStart = {
  pointerId: number;
  screenX: number;
  screenY: number;
  size: FrameSize;
};

/**
 * 틀의 지금 크기를 잽니다.
 * @param {RefObject<HTMLElement | null>} frameRef - 창 전체를 차지하는 틀
 * @returns {FrameSize | null} 크기. 틀이 아직 없으면 null
 */
function measure(frameRef: RefObject<HTMLElement | null>): FrameSize | null {
  const frame = frameRef.current;
  if (frame === null) {
    return null;
  }
  const box = frame.getBoundingClientRect();
  return { width: Math.round(box.width), height: Math.round(box.height) };
}

/**
 * 모서리 손잡이로 창의 크기를 바꾸는 처리기와, 끄는 동안의 크기를 돌려줍니다.
 * @param {RefObject<HTMLElement | null>} frameRef - 창 전체를 차지하는 틀
 * @param {FrameResizeOptions | null} options - 크기의 한도와 기억하는 동작. 크기를 바꿀 수 없는 창이면 null
 * @returns {FrameResizeView} 끄는 동안의 크기와 손잡이의 처리기
 */
export function useFrameResize(
  frameRef: RefObject<HTMLElement | null>,
  options: FrameResizeOptions | null,
): FrameResizeView {
  const [draft, setDraft] = useState<FrameSize | null>(null);
  const startRef = useRef<DragStart | null>(null);
  const draftRef = useRef<FrameSize | null>(null);

  const onPointerDown = useCallback(
    (event: PointerEvent<HTMLElement>): void => {
      const size = measure(frameRef);
      if (options === null || size === null || event.button !== 0) {
        return;
      }
      // 1) 창 밖으로 나가도 놓치지 않게 마우스를 잡아 두고, 시작할 때의 크기와 자리를 적어 둡니다.
      event.preventDefault();
      event.currentTarget.setPointerCapture(event.pointerId);
      startRef.current = {
        pointerId: event.pointerId,
        screenX: event.screenX,
        screenY: event.screenY,
        size,
      };
      // 2) 지금 크기부터 입혀, 내용에 맞춰 줄어들던 창이 끄는 동안 흔들리지 않게 합니다.
      draftRef.current = size;
      setDraft(size);
      options.onStart?.();
    },
    [frameRef, options],
  );

  const onPointerMove = useCallback(
    (event: PointerEvent<HTMLElement>): void => {
      const start = startRef.current;
      if (options === null || start === null || event.pointerId !== start.pointerId) {
        return;
      }
      const moved = { dx: event.screenX - start.screenX, dy: event.screenY - start.screenY };
      const next = resizeByDrag(start.size, moved, options.min, options.max);
      draftRef.current = next;
      setDraft(next);
    },
    [options],
  );

  /** 끌기를 끝내고 마지막 크기를 기억하게 합니다. */
  const finish = useCallback(
    (event: PointerEvent<HTMLElement>): void => {
      const start = startRef.current;
      if (start === null || event.pointerId !== start.pointerId) {
        return;
      }
      startRef.current = null;
      const last = draftRef.current;
      draftRef.current = null;
      setDraft(null);
      if (options !== null && last !== null) {
        options.onCommit(last);
      }
    },
    [options],
  );

  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>): void => {
      const step = resizeStepOf(event.key);
      const size = measure(frameRef);
      if (options === null || step === null || size === null) {
        return;
      }
      event.preventDefault();
      options.onStart?.();
      const grown = { width: size.width + step.dx, height: size.height + step.dy };
      options.onCommit(clampFrameSize(grown, options.min, options.max));
    },
    [frameRef, options],
  );

  return {
    draft,
    gripHandlers: {
      onPointerDown,
      onPointerMove,
      onPointerUp: finish,
      onPointerCancel: finish,
      onKeyDown,
    },
  };
}
