/**
 * @file HostedFrame.tsx
 * @description 판이나 기능 창 하나를 작은 창 가득 그리는 틀 — 내용의 크기와 자리를 창을 띄운 쪽에 알립니다(UX-01~03).
 * @module common/components/hosted-frame/HostedFrame
 *
 * 창은 내용만큼만 차지합니다. 그래서 틀은 창의 크기(vw, vh)에 기대지 않고 내용의 크기로 놓이고,
 * 잰 크기를 호스트 에이전트에 알려 창을 그 크기로 맞추게 합니다. 내용이 비면 창을 띄우지 않습니다.
 * 제목 줄(`data-window-drag`)을 잡아 끌면 창을 띄운 쪽이 창을 옮깁니다.
 * 오른쪽 아래 모서리의 손잡이를 끌면 틀의 크기를 바꾸고(UX-02), 창을 띄운 쪽이 그 크기를 따라 창을 맞춥니다.
 */

"use client";

import { useMemo, useRef, type CSSProperties, type ReactNode } from "react";

import { HostedWindowContext } from "@/common/components/hosted-frame/HostedWindowContext";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { useFrameResize, type FrameResizeOptions } from "@/common/hooks/useFrameResize";
import { useHostWindowFrame, type HostFrameOptions } from "@/common/hooks/useHostWindowFrame";
import type { FrameSize } from "@/common/lib/frameResize";

import styles from "./HostedFrame.module.css";

/** 모서리를 끌어 크기를 바꾸는 창에 넘기는 것. */
export type HostedFrameResize = {
  /** 가장 작은 크기 */
  min: FrameSize;
  /** 가장 큰 크기. 없으면 모니터에서 쓸 수 있는 자리까지입니다. */
  max?: FrameSize;
  /** 손잡이의 설명(끌거나 화살표 키로 바꾼다는 안내) */
  label: string;
  /** 바꾸기 시작할 때. 창의 자리를 붙박아 두는 데 씁니다. */
  onStart?: () => void;
  /** 바꾼 크기를 기억합니다. */
  onCommit: (size: FrameSize) => void;
};

type HostedFrameProps = {
  /** 창의 이름과 자리, 띄울지 */
  frame: HostFrameOptions;
  /** 틀의 너비(CSS 화소). 없으면 내용의 너비를 따릅니다. */
  width?: number;
  /** 틀의 높이(CSS 화소). 없으면 내용의 높이를 따릅니다. */
  height?: number;
  /** 틀의 높이 한도(CSS 화소). 넘치면 내용 가운데 줄어들 수 있는 것이 줄어듭니다. */
  maxHeight?: number;
  /**
   * 너비와 높이가 사용자가 끌어서 정한 크기인지. 켜면 내용이 틀을 채우고 넘치는 것은 안에서 굴립니다
   * (판과 떠 있는 창의 CSS가 `data-frame-sized`를 읽습니다).
   */
  isSized?: boolean;
  /** 모서리를 끌어 크기를 바꾸게 할 때. 없으면 손잡이를 그리지 않습니다. */
  resize?: HostedFrameResize;
  /** 제목 줄이 없는 내용 위에, 잡아 끌 손잡이 줄을 둘지 */
  hasGrip?: boolean;
  /**
   * 내용이 화면 하나를 통째로 그리는지(첫 설정 화면). 켜면 그 안의 떠 있는 창은 한 화면 안에서처럼
   * 스스로 자리를 잡고 끌려 다닙니다.
   */
  isWholeScreen?: boolean;
  children: ReactNode;
};

/**
 * 손잡이 줄의 그림(점 여섯 개)을 그립니다.
 * @returns {ReactNode} 가로로 놓인 점 여섯 개
 */
function GripDots(): ReactNode {
  return (
    <svg width="26" height="6" viewBox="0 0 26 6" aria-hidden="true">
      {[3, 7, 11, 15, 19, 23].map((x) => (
        <circle key={x} cx={x} cy="3" r="1.2" fill="currentColor" />
      ))}
    </svg>
  );
}

/**
 * 크기를 바꾸는 손잡이의 그림(빗금 둘)을 그립니다.
 * @returns {ReactNode} 모서리의 빗금
 */
function ResizeMark(): ReactNode {
  return (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
      <path d="M9 3L3 9M9 7L7 9" fill="none" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  );
}

/**
 * 작은 창 가득 내용을 그리고, 내용의 크기를 창을 띄운 쪽에 알립니다.
 * @param {HostedFrameProps} props - 창의 이름과 자리, 크기의 한도, 크기를 바꾸는 손잡이, 손잡이 줄, 화면 하나를 통째로 그리는지, 내용
 * @returns {ReactNode} 창 전체를 차지하는 틀
 */
export function HostedFrame({
  frame,
  width,
  height,
  maxHeight,
  isSized = false,
  resize,
  hasGrip = false,
  isWholeScreen = false,
  children,
}: HostedFrameProps): ReactNode {
  const frameRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const screen = useAvailableScreen();
  useHostWindowFrame(frameRef, contentRef, frame);

  // 모서리를 끄는 동안에는 끌고 있는 크기를 입혀 봅니다. 크기의 한도는 모니터에서 쓸 수 있는 자리입니다.
  const resizeOptions = useMemo<FrameResizeOptions | null>(() => {
    if (resize === undefined) {
      return null;
    }
    const max = resize.max ?? { width: screen.width, height: screen.height };
    return { min: resize.min, max, onStart: resize.onStart, onCommit: resize.onCommit };
  }, [resize, screen.width, screen.height]);
  const { draft, gripHandlers } = useFrameResize(frameRef, resizeOptions);
  const isFilled = isSized || draft !== null;

  // 내용이 화면의 크기를 알 수 있게 CSS 변수로 내려 줍니다(창의 크기는 내용의 크기라 쓸 수 없음).
  const style = {
    width: draft?.width ?? width,
    height: draft?.height ?? height,
    maxHeight: draft === null ? maxHeight : undefined,
    "--frd-avail-width": `${screen.width}px`,
    "--frd-avail-height": `${screen.height}px`,
  } as CSSProperties;

  return (
    <HostedWindowContext.Provider value={!isWholeScreen}>
      <div
        ref={frameRef}
        className={styles.frame}
        style={style}
        data-frame-sized={isFilled ? "" : undefined}
      >
        {hasGrip && (
          <div className={styles.grip} data-window-drag aria-hidden="true">
            <GripDots />
          </div>
        )}
        <div ref={contentRef} className={styles.content}>
          {children}
        </div>
        {resize !== undefined && (
          <button
            type="button"
            className={styles.resizeGrip}
            aria-label={resize.label}
            title={resize.label}
            {...gripHandlers}
          >
            <ResizeMark />
          </button>
        )}
      </div>
    </HostedWindowContext.Provider>
  );
}
