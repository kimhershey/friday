/**
 * @file useWindowDrag.ts
 * @description 떠 있는 창을 제목 줄로 끌어 옮기거나 화살표 키로 옮기는 훅입니다.
 * @module common/hooks/useWindowDrag
 *
 * 창은 놓인 틀(offsetParent) 안에서만 움직이고, 제목 줄은 언제나 틀 안에 남습니다.
 */

"use client";

import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
} from "react";

/** 화살표 키를 한 번 누를 때 옮기는 거리(px). */
const NUDGE_STEP = 16;

/** 창을 아래로 끝까지 내려도 틀 안에 남기는 높이(px). 제목 줄과 그 아래 여백입니다. */
const VISIBLE_HEIGHT = 84;

/** 제목 줄 안에서 끌기를 시작하지 않는 요소. 단추와 링크는 그대로 눌립니다. */
const NO_DRAG_SELECTOR = "a, button:not([data-drag-handle])";

const NUDGE_STEPS: Readonly<Record<string, readonly [number, number]>> = {
  ArrowLeft: [-NUDGE_STEP, 0],
  ArrowRight: [NUDGE_STEP, 0],
  ArrowUp: [0, -NUDGE_STEP],
  ArrowDown: [0, NUDGE_STEP],
};

/**
 * 화살표 키가 창을 옮기는 거리를 읽습니다.
 * @param {string} key - 누른 키
 * @returns {readonly [number, number] | null} 가로와 세로로 옮길 거리(px). 화살표 키가 아니면 null
 */
export function nudgeStepOf(key: string): readonly [number, number] | null {
  return Object.hasOwn(NUDGE_STEPS, key) ? NUDGE_STEPS[key] : null;
}

export type WindowPosition = {
  x: number;
  y: number;
};

type HeldPointer = {
  pointerX: number;
  pointerY: number;
  windowX: number;
  windowY: number;
};

export type WindowDragOptions = {
  /** 기억해 둔 자리. 없거나 null이면 처음 자리에서 시작합니다. 바뀌면 그 자리로 옮깁니다. */
  saved?: WindowPosition | null;
  /** 창을 옮기고 놓았을 때(끌기를 마쳤거나 화살표 키로 옮겼을 때) 그 자리를 알립니다. */
  onSettle?: (position: WindowPosition) => void;
};

export type WindowDrag = {
  /** 끌어 옮긴 자리. 아직 옮기지 않았으면 null(처음 자리는 스타일이 정합니다) */
  position: WindowPosition | null;
  /** 제목 줄에 거는 처리기 */
  titleBarHandlers: {
    onPointerDown: (event: PointerEvent<HTMLElement>) => void;
    onPointerMove: (event: PointerEvent<HTMLElement>) => void;
    onPointerUp: () => void;
    onPointerCancel: () => void;
  };
  /** 옮기기 단추에 거는 처리기. 화살표 키로 옮깁니다. */
  onHandleKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
};

/**
 * 자리를 틀 안으로 맞춥니다.
 * @param {number} x - 옮기려는 가로 자리
 * @param {number} y - 옮기려는 세로 자리
 * @param {HTMLElement} element - 창
 * @returns {WindowPosition} 틀 안으로 맞춘 자리
 */
export function clampToFrame(x: number, y: number, element: HTMLElement): WindowPosition {
  const frame = element.offsetParent;
  if (!(frame instanceof HTMLElement)) {
    return { x: Math.round(x), y: Math.round(y) };
  }
  const maxX = Math.max(frame.clientWidth - element.offsetWidth, 0);
  const maxY = Math.max(frame.clientHeight - VISIBLE_HEIGHT, 0);
  return {
    x: Math.min(Math.max(Math.round(x), 0), maxX),
    y: Math.min(Math.max(Math.round(y), 0), maxY),
  };
}

/**
 * 두 자리가 같은지 봅니다.
 * @param {WindowPosition | null} one - 한 자리
 * @param {WindowPosition | null} other - 다른 자리
 * @returns {boolean} 둘 다 없거나 좌표가 같으면 true
 */
function isSamePosition(one: WindowPosition | null, other: WindowPosition | null): boolean {
  if (one === null || other === null) {
    return one === other;
  }
  return one.x === other.x && one.y === other.y;
}

/**
 * 창을 끌어 옮기는 데 필요한 자리와 처리기를 돌려줍니다.
 * @param {RefObject<HTMLElement | null>} windowRef - 옮길 창
 * @param {WindowDragOptions} [options] - 기억해 둔 자리와, 옮긴 자리를 알릴 함수
 * @returns {WindowDrag} 자리와 처리기
 */
export function useWindowDrag(
  windowRef: RefObject<HTMLElement | null>,
  options: WindowDragOptions = {},
): WindowDrag {
  const saved = options.saved ?? null;
  const { onSettle } = options;
  const [position, setPosition] = useState<WindowPosition | null>(saved);
  const [seenSaved, setSeenSaved] = useState<WindowPosition | null>(saved);
  const heldRef = useRef<HeldPointer | null>(null);
  // 끄는 동안의 마지막 자리. 놓을 때 알립니다.
  const draggedRef = useRef<WindowPosition | null>(null);

  // 기억해 둔 자리가 바뀌면(뒤늦게 가져왔거나 처음 자리로 되돌렸으면) 그 자리로 옮깁니다.
  if (!isSamePosition(saved, seenSaved)) {
    setSeenSaved(saved);
    setPosition(saved);
  }

  // 기억해 둔 자리가 지금의 틀 밖이면(화면이 작아졌으면) 안으로 맞춥니다. 기억은 그대로 둡니다.
  useLayoutEffect(() => {
    const element = windowRef.current;
    if (element === null || position === null) {
      return;
    }
    const fitted = clampToFrame(position.x, position.y, element);
    if (!isSamePosition(fitted, position)) {
      setPosition(fitted);
    }
  }, [position, windowRef]);

  const onPointerDown = useCallback(
    (event: PointerEvent<HTMLElement>) => {
      const element = windowRef.current;
      const target = event.target;
      const isOnControl = target instanceof Element && target.closest(NO_DRAG_SELECTOR) !== null;
      if (element === null || isOnControl) {
        return;
      }
      heldRef.current = {
        pointerX: event.clientX,
        pointerY: event.clientY,
        windowX: element.offsetLeft,
        windowY: element.offsetTop,
      };
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    [windowRef],
  );

  const onPointerMove = useCallback(
    (event: PointerEvent<HTMLElement>) => {
      const element = windowRef.current;
      const held = heldRef.current;
      if (element === null || held === null) {
        return;
      }
      // 포인터가 움직인 만큼 창을 옮깁니다.
      const x = held.windowX + (event.clientX - held.pointerX);
      const y = held.windowY + (event.clientY - held.pointerY);
      const next = clampToFrame(x, y, element);
      draggedRef.current = next;
      setPosition(next);
    },
    [windowRef],
  );

  const release = useCallback(() => {
    heldRef.current = null;
    // 끌어서 옮겼을 때만 알립니다. 제목 줄을 누르기만 한 것은 옮긴 것이 아닙니다.
    const dragged = draggedRef.current;
    draggedRef.current = null;
    if (dragged !== null) {
      onSettle?.(dragged);
    }
  }, [onSettle]);

  const onHandleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      const element = windowRef.current;
      if (element === null || !Object.hasOwn(NUDGE_STEPS, event.key)) {
        return;
      }
      event.preventDefault();
      const [stepX, stepY] = NUDGE_STEPS[event.key];
      const next = clampToFrame(element.offsetLeft + stepX, element.offsetTop + stepY, element);
      setPosition(next);
      onSettle?.(next);
    },
    [windowRef, onSettle],
  );

  return {
    position,
    titleBarHandlers: {
      onPointerDown,
      onPointerMove,
      onPointerUp: release,
      onPointerCancel: release,
    },
    onHandleKeyDown,
  };
}
