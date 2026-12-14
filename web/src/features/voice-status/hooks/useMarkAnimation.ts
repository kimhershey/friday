/**
 * @file useMarkAnimation.ts
 * @description 가운데 마크의 막대를 화면이 그려질 때마다 움직이는 훅입니다.
 * @module features/voice-status/hooks/useMarkAnimation
 *
 * 막대 120개의 길이를 React 상태로 두면 초당 60번 다시 그리게 되므로, 그려진 선의 속성을 직접 고칩니다.
 * 막대가 멈춘 상태(음소거, 연결 끊김)에서는 목표 길이에 닿으면 그리기를 멈추고, 천천히 움직이는 상태는 덜 자주 그립니다.
 */

"use client";

import { useEffect, useRef, type RefObject } from "react";

import { useTheme } from "@/common/theme/useTheme";
import { BAR_COUNT, BAR_MIN_LENGTH, barEndY } from "@/features/voice-status/lib/markGeometry";
import {
  easeLengths,
  fillTargetLengths,
  frameIntervalMs,
  hasSettled,
  isStillState,
  usableSample,
} from "@/features/voice-status/lib/markMotion";
import type { LevelReading, VoiceState } from "@/features/voice-status/types/voiceStatus";

/** 창이 가려졌다가 돌아왔을 때 한 번에 크게 움직이지 않도록 두는, 그림 사이 시간의 위쪽 한도(ms). */
const MAX_FRAME_MS = 100;

/**
 * 막대의 길이를 선의 끝 자리에 적습니다.
 * @param {SVGGElement} group - 막대 선들을 담은 묶음
 * @param {Float32Array} lengths - 막대별 길이
 */
function drawBars(group: SVGGElement, lengths: Float32Array): void {
  const lines = group.children;
  const count = Math.min(lines.length, lengths.length);
  for (let index = 0; index < count; index += 1) {
    lines[index].setAttribute("y2", barEndY(lengths[index]).toFixed(2));
  }
}

/**
 * 상태와 소리 크기에 따라 막대를 움직입니다.
 * @param {VoiceState} state - 음성 상태
 * @param {RefObject<LevelReading | null>} [levels] - 마지막으로 받은 측정값. 없으면 시간에 따라서만 움직입니다.
 * @returns {RefObject<SVGGElement | null>} 막대 선들을 담은 묶음에 붙일 ref
 */
export function useMarkAnimation(
  state: VoiceState,
  levels?: RefObject<LevelReading | null>,
): RefObject<SVGGElement | null> {
  const barsRef = useRef<SVGGElement | null>(null);
  // 상태가 바뀌어도 막대가 튀지 않게 지금 길이를 이어 씁니다.
  const lengthsRef = useRef<Float32Array | null>(null);
  // 설정 창에서 고른 움직임. 운영체제를 따를 때는 그 설정에 맞춘 값입니다.
  const { motion } = useTheme();

  useEffect(() => {
    const group = barsRef.current;
    if (group === null) {
      return;
    }
    if (lengthsRef.current === null) {
      lengthsRef.current = new Float32Array(BAR_COUNT).fill(BAR_MIN_LENGTH);
    }
    const lengths = lengthsRef.current;
    const target = new Float32Array(BAR_COUNT);

    // 움직임을 줄일 때는 상태의 모양만 멈춘 그림으로 보입니다.
    if (motion === "reduced") {
      fillTargetLengths(state, 0, null, target);
      lengths.set(target);
      drawBars(group, lengths);
      return;
    }

    // 그림마다 목표 길이를 세고, 지금 길이를 그쪽으로 옮겨 그립니다.
    const intervalMs = frameIntervalMs(state);
    const isStill = isStillState(state);
    let previousMs: number | null = null;
    let frame = 0;
    const step = (nowMs: number): void => {
      // 천천히 움직이는 상태는 정한 시간이 지나기 전에는 건너뜁니다.
      const elapsedMs = previousMs === null ? null : nowMs - previousMs;
      if (elapsedMs !== null && elapsedMs < intervalMs) {
        frame = window.requestAnimationFrame(step);
        return;
      }
      const deltaMs = elapsedMs === null ? 0 : Math.min(MAX_FRAME_MS, elapsedMs);
      previousMs = nowMs;
      const sample = usableSample(state, levels?.current ?? null, performance.now());
      fillTargetLengths(state, nowMs, sample, target);
      easeLengths(lengths, target, deltaMs, state);
      drawBars(group, lengths);
      // 멈춘 상태에서 목표에 닿았으면 더 그리지 않습니다. 상태가 바뀌면 이 훅이 다시 시작합니다.
      if (isStill && hasSettled(lengths, target)) {
        return;
      }
      frame = window.requestAnimationFrame(step);
    };
    frame = window.requestAnimationFrame(step);

    return () => window.cancelAnimationFrame(frame);
  }, [state, levels, motion]);

  return barsRef;
}
