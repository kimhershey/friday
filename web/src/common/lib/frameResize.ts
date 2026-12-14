/**
 * @file frameResize.ts
 * @description 따로 띄운 창의 크기를 모서리를 끌어 바꿀 때의 계산입니다(UX-02).
 * @module common/lib/frameResize
 *
 * 창의 왼쪽 위는 그대로 두고 오른쪽 아래 모서리가 마우스를 따라갑니다. 길이는 모두 CSS 화소입니다.
 */

/** 창의 크기(CSS 화소). */
export type FrameSize = {
  width: number;
  height: number;
};

/** 화살표 키 한 번에 바뀌는 길이(CSS 화소). 창을 옮기는 걸음(useWindowDrag)과 같습니다. */
export const RESIZE_KEY_STEP = 24;

/**
 * 길이를 한도 안의 정수로 맞춥니다. 한도가 뒤집혀 있으면(화면이 아주 작을 때) 작은 쪽 한도를 따릅니다.
 * @param {number} value - 맞출 길이
 * @param {number} min - 가장 작은 길이
 * @param {number} max - 가장 큰 길이
 * @returns {number} 한도 안의 정수
 */
function clampLength(value: number, min: number, max: number): number {
  const upper = Math.max(min, max);
  return Math.round(Math.min(Math.max(value, min), upper));
}

/**
 * 크기를 한도 안으로 맞춥니다.
 * @param {FrameSize} size - 맞출 크기
 * @param {FrameSize} min - 가장 작은 크기
 * @param {FrameSize} max - 가장 큰 크기(모니터에서 쓸 수 있는 자리)
 * @returns {FrameSize} 한도 안의 크기
 */
export function clampFrameSize(size: FrameSize, min: FrameSize, max: FrameSize): FrameSize {
  return {
    width: clampLength(size.width, min.width, max.width),
    height: clampLength(size.height, min.height, max.height),
  };
}

/**
 * 모서리를 끈 거리만큼 크기를 바꿉니다.
 * @param {FrameSize} start - 끌기 시작할 때의 크기
 * @param {{ dx: number; dy: number }} moved - 마우스가 움직인 거리
 * @param {FrameSize} min - 가장 작은 크기
 * @param {FrameSize} max - 가장 큰 크기
 * @returns {FrameSize} 바뀐 크기
 */
export function resizeByDrag(
  start: FrameSize,
  moved: { dx: number; dy: number },
  min: FrameSize,
  max: FrameSize,
): FrameSize {
  return clampFrameSize(
    { width: start.width + moved.dx, height: start.height + moved.dy },
    min,
    max,
  );
}

/**
 * 화살표 키가 크기를 어느 쪽으로 바꾸는지 읽습니다. 오른쪽과 아래는 키우고 왼쪽과 위는 줄입니다.
 * @param {string} key - 누른 키
 * @returns {{ dx: number; dy: number } | null} 바뀔 길이. 화살표 키가 아니면 null
 */
export function resizeStepOf(key: string): { dx: number; dy: number } | null {
  if (key === "ArrowRight") {
    return { dx: RESIZE_KEY_STEP, dy: 0 };
  }
  if (key === "ArrowLeft") {
    return { dx: -RESIZE_KEY_STEP, dy: 0 };
  }
  if (key === "ArrowDown") {
    return { dx: 0, dy: RESIZE_KEY_STEP };
  }
  if (key === "ArrowUp") {
    return { dx: 0, dy: -RESIZE_KEY_STEP };
  }
  return null;
}
