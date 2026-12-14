/**
 * @file useHostWindowFrame.ts
 * @description 따로 띄운 창 안의 화면이 내용의 크기, 자리, 끌 수 있는 자리를 창을 띄운 쪽에 알리는 훅입니다(UX-01~03).
 * @module common/hooks/useHostWindowFrame
 *
 * 호스트 에이전트의 창 안에서만 일합니다. 브라우저로 연 화면에는 알릴 곳이 없어 아무것도 하지 않습니다.
 * 내용의 크기가 바뀌면 바로 알리고, 바뀐 것이 없어도 간격을 두고 다시 알려 창을 띄운 쪽이 놓친 것을 메웁니다.
 */

"use client";

import { useEffect, useRef, type RefObject } from "react";

import {
  hostReportKey,
  measureDragRegions,
  readHostWindow,
  type DragRegions,
  type HostFrame,
  type HostHome,
  type HostPlace,
} from "@/common/lib/hostWindow";

/** 내용의 크기를 살피는 간격(ms). */
const WATCH_INTERVAL_MS = 100;

/** 바뀐 것이 없어도 다시 알리는 간격(ms). */
const REPEAT_INTERVAL_MS = 1000;

const NO_DRAG_REGIONS: DragRegions = { handles: [], holes: [] };

export type HostFrameOptions = {
  /** 자리를 기억하는 이름 */
  name: string;
  /** 옮긴 적이 없을 때의 처음 자리 */
  home: HostHome;
  /** 기억해 둔 자리. 옮긴 적이 없으면 null */
  place: HostPlace | null;
  /** 알릴 준비가 됐는지. 기억해 둔 자리를 가져오기 전에는 알리지 않습니다. */
  isReady: boolean;
  /** 창을 띄울지. 끄면 크기를 0으로 알려 창을 감춥니다. */
  isShown: boolean;
  /** 뜰 때 포커스를 받을지 */
  takesFocus: boolean;
  /** 제목 줄을 잡아 창을 옮길 수 있는지. 모니터를 덮는 창(첫 설정 화면)에서는 끕니다. 적지 않으면 옮길 수 있습니다. */
  isDraggable?: boolean;
  /** 잰 크기를 알고 싶을 때. 창을 띄우지 않으면 0을 알립니다. */
  onSize?: (size: { width: number; height: number }) => void;
};

/**
 * 창의 크기와 자리, 끌 수 있는 자리를 창을 띄운 쪽에 알립니다.
 * @param {RefObject<HTMLElement | null>} frameRef - 창 전체를 차지하는 틀
 * @param {RefObject<HTMLElement | null>} contentRef - 틀 안의 내용. 내용이 비면 창을 띄우지 않습니다.
 * @param {HostFrameOptions} options - 이름, 자리, 띄울지
 * @returns {void}
 */
export function useHostWindowFrame(
  frameRef: RefObject<HTMLElement | null>,
  contentRef: RefObject<HTMLElement | null>,
  options: HostFrameOptions,
): void {
  // 살피는 일을 다시 걸지 않고도 최신 값을 쓰도록 ref에 둡니다.
  const optionsRef = useRef(options);
  const reportRef = useRef<(() => void) | null>(null);

  // 그릴 때마다 최신 값을 적고 바로 한 번 알립니다(창을 열고 닫는 것이 간격을 기다리지 않게).
  useEffect(() => {
    optionsRef.current = options;
    reportRef.current?.();
  });

  useEffect(() => {
    let lastKey: string | null = null;
    let lastSentAt = 0;
    let lastSize = "";

    /** 지금의 크기를 재어, 바뀌었거나 알린 지 오래됐으면 알립니다. */
    const report = (): void => {
      const current = optionsRef.current;
      const frame = frameRef.current;
      const content = contentRef.current;
      if (!current.isReady || frame === null || content === null) {
        return;
      }

      // 1) 내용이 비었거나 띄우지 않기로 했으면 크기를 0으로 알립니다.
      const box = frame.getBoundingClientRect();
      const hasContent = content.getBoundingClientRect().height >= 1;
      const isShown = current.isShown && hasContent;
      const width = isShown ? Math.ceil(box.width) : 0;
      const height = isShown ? Math.ceil(box.height) : 0;
      const size = `${width}x${height}`;
      if (size !== lastSize) {
        lastSize = size;
        current.onSize?.({ width, height });
      }

      // 2) 알릴 곳은 화면이 열린 뒤에 생기므로 그때그때 찾습니다.
      const host = readHostWindow(window);
      if (host === null) {
        return;
      }
      const hostFrame: HostFrame = {
        name: current.name,
        width,
        height,
        home: current.home,
        place: current.place,
        focus: current.takesFocus,
      };
      const isDraggable = isShown && current.isDraggable !== false;
      const regions = isDraggable ? measureDragRegions(document) : NO_DRAG_REGIONS;

      // 3) 앞서 알린 것과 같고 알린 지 얼마 안 됐으면 넘어갑니다.
      const key = hostReportKey(hostFrame, regions);
      const now = performance.now();
      const isRepeatDue = now - lastSentAt >= REPEAT_INTERVAL_MS;
      if (key === lastKey && !isRepeatDue) {
        return;
      }
      lastKey = key;
      lastSentAt = now;
      // 끌 수 있는 자리를 먼저 알려, 창이 뜨자마자 제목 줄을 잡을 수 있게 합니다.
      host.setDragRegions(regions);
      host.setFrame(hostFrame);
    };

    reportRef.current = report;
    const timer = window.setInterval(report, WATCH_INTERVAL_MS);
    const observer = new ResizeObserver(report);
    if (frameRef.current !== null) {
      observer.observe(frameRef.current);
    }
    if (contentRef.current !== null) {
      observer.observe(contentRef.current);
    }
    window.addEventListener("pywebviewready", report);
    report();

    return () => {
      reportRef.current = null;
      window.clearInterval(timer);
      observer.disconnect();
      window.removeEventListener("pywebviewready", report);
    };
  }, [frameRef, contentRef]);
}
