/**
 * @file FridayMark.tsx
 * @description 가운데 FRIDAY 마크 — 원형 막대 고리와 가운데 글자로 음성 상태를 보여 줍니다(UI-02, UI-09).
 * @module features/voice-status/components/friday-mark/FridayMark
 *
 * 고리와 막대의 좌표는 시안(2판, Mark) 그대로이고, 시안 3판의 빛무리와 천천히 도는 바깥 고리, 빛 알갱이를 더했습니다.
 * 색과 함께 막대의 움직임과 고리의 모양도 상태마다 다릅니다.
 */

"use client";

import { useId, type CSSProperties, type ReactNode, type RefObject } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useMarkAnimation } from "@/features/voice-status/hooks/useMarkAnimation";
import {
  BAR_COUNT,
  BAR_INNER_RADIUS,
  BAR_MAX_LENGTH,
  BAR_MIN_LENGTH,
  MARK_CENTER,
  MARK_VIEW_BOX,
  TICK_COUNT,
  TICK_INNER_RADIUS,
  TICK_OUTER_RADIUS,
  angleAt,
  barEndY,
  formatMarkLetters,
} from "@/features/voice-status/lib/markGeometry";
import type {
  LevelReading,
  VoiceState,
  VoiceStatus,
} from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./FridayMark.module.css";

type FridayMarkProps = {
  /** 지금의 음성 상태 */
  status: VoiceStatus;
  /** 마지막으로 받은 소리 크기 측정값. 없으면 시간에 따라서만 움직입니다. */
  levels?: RefObject<LevelReading | null>;
};

const TONE_CLASSES: Readonly<Record<VoiceState, string>> = {
  idle: styles.toneIdle,
  listening: styles.toneListening,
  thinking: styles.toneThinking,
  speaking: styles.toneSpeaking,
  working: styles.toneWorking,
  approval: styles.toneApproval,
  muted: styles.toneMuted,
  unavailable: styles.toneUnavailable,
};

/** 바깥 호 곁의 점 세 개(시안의 자리). */
const ARC_DOTS = [
  { x: -16.72, y: 91.84 },
  { x: -16.98, y: 102.04 },
  { x: -16.36, y: 112.23 },
] as const;

/** 마크의 둘레를 도는 빛 알갱이 셋(시안 3판의 자리). 마지막 것은 바깥 호의 색을 씁니다. */
const PARTICLES = [
  { x: 100, y: -24, glow: 5, core: 2, isArcTone: false },
  { x: 207.4, y: 162, glow: 4, core: 1.5, isArcTone: false },
  { x: -7.4, y: 162, glow: 3.4, core: 1.3, isArcTone: true },
] as const;

/** 빛무리의 반지름. 바탕 원(119)의 바깥으로 번집니다. */
const HALO_RADIUS = 132;

const BAR_INDEXES = Array.from({ length: BAR_COUNT }, (_, index) => index);
const TICK_INDEXES = Array.from({ length: TICK_COUNT }, (_, index) => index);
const CENTER_SHIFT = `translate(${MARK_CENTER} ${MARK_CENTER})`;

/**
 * 가운데 마크를 그립니다.
 * @param {FridayMarkProps} props - 음성 상태와 소리 크기 측정값
 * @returns {ReactNode} 마크
 */
export function FridayMark({ status, levels }: FridayMarkProps): ReactNode {
  const { strings, t } = useLocale();
  const barsRef = useMarkAnimation(status.state, levels);
  // 한 화면에 마크가 여럿이어도 그림의 이름이 겹치지 않게 합니다.
  const paintId = useId();
  const haloId = `${paintId}-halo`;
  const coreId = `${paintId}-core`;
  const barId = `${paintId}-bar`;

  const stateLabel = pickLabel(strings.voiceStatus.state, status.state, status.state);
  const isFollowUp = status.followUpSeconds !== null;
  const classNames = [styles.mark, TONE_CLASSES[status.state]];
  if (isFollowUp) {
    classNames.push(styles.followUp);
  }
  // 후속 대기 시간에 맞춰 바깥 눈금이 차례로 꺼지도록 시간을 넘깁니다.
  const markStyle = { "--follow-up-seconds": status.followUpSeconds ?? 0 } as CSSProperties;

  return (
    <svg
      className={classNames.join(" ")}
      style={markStyle}
      viewBox={MARK_VIEW_BOX}
      role="img"
      aria-label={t("voiceStatus.markLabel", { state: stateLabel })}
    >
      <defs>
        <radialGradient
          id={haloId}
          cx={MARK_CENTER}
          cy={MARK_CENTER}
          r={HALO_RADIUS}
          gradientUnits="userSpaceOnUse"
        >
          <stop className={styles.toneStop} offset="0.72" stopOpacity="0.34" />
          <stop className={styles.toneStop} offset="0.86" stopOpacity="0.12" />
          <stop className={styles.toneStop} offset="1" stopOpacity="0" />
        </radialGradient>
        <radialGradient
          id={coreId}
          cx={MARK_CENTER}
          cy={MARK_CENTER}
          r="52"
          gradientUnits="userSpaceOnUse"
        >
          <stop className={styles.toneStop} offset="0" stopOpacity="0.05" />
          <stop className={styles.toneStop} offset="0.7" stopOpacity="0.12" />
          <stop className={styles.toneStop} offset="1" stopOpacity="0.34" />
        </radialGradient>
        <linearGradient
          id={barId}
          x1="0"
          y1={-BAR_INNER_RADIUS}
          x2="0"
          y2={-(BAR_INNER_RADIUS + BAR_MAX_LENGTH)}
          gradientUnits="userSpaceOnUse"
        >
          <stop className={styles.toneStop} offset="0" />
          <stop className={styles.toneStop} offset="1" stopOpacity="0.5" />
        </linearGradient>
      </defs>
      <circle
        className={styles.halo}
        cx={MARK_CENTER}
        cy={MARK_CENTER}
        r={HALO_RADIUS}
        fill={`url(#${haloId})`}
      />
      <circle className={styles.disc} cx={MARK_CENTER} cy={MARK_CENTER} r="119" />
      <circle className={styles.discInner} cx={MARK_CENTER} cy={MARK_CENTER} r="99" />
      <circle className={styles.outline} cx={MARK_CENTER} cy={MARK_CENTER} r="102" />
      <g className={styles.ticks} transform={CENTER_SHIFT}>
        {TICK_INDEXES.map((index) => (
          <line
            key={index}
            y1={-TICK_INNER_RADIUS}
            y2={-TICK_OUTER_RADIUS}
            transform={`rotate(${angleAt(index, TICK_COUNT)})`}
            style={{ "--tick-share": index / TICK_COUNT } as CSSProperties}
          />
        ))}
      </g>
      {/* 바깥 고리는 천천히, 바깥 호는 반대쪽으로 더 천천히 돕니다. */}
      <g className={styles.spin}>
        <circle
          className={styles.sweep}
          cx={MARK_CENTER}
          cy={MARK_CENTER}
          r="112"
          transform={`rotate(-25 ${MARK_CENTER} ${MARK_CENTER})`}
        />
      </g>
      <g className={`${styles.spin} ${styles.spinBack}`}>
        <circle
          className={styles.arc}
          cx={MARK_CENTER}
          cy={MARK_CENTER}
          r="117"
          transform={`rotate(190 ${MARK_CENTER} ${MARK_CENTER})`}
        />
        {ARC_DOTS.map((dot) => (
          <circle key={dot.y} className={styles.arcDot} cx={dot.x} cy={dot.y} r="1.3" />
        ))}
      </g>
      <g className={`${styles.spin} ${styles.particles}`}>
        {PARTICLES.map((particle) => {
          const toneClass = particle.isArcTone ? styles.particleArc : styles.particleTone;
          return (
            <g key={particle.x} className={toneClass}>
              <circle cx={particle.x} cy={particle.y} r={particle.glow} fillOpacity="0.22" />
              <circle cx={particle.x} cy={particle.y} r={particle.core} />
            </g>
          );
        })}
      </g>
      <circle cx={MARK_CENTER} cy={MARK_CENTER} r="52" fill={`url(#${coreId})`} />
      <circle className={styles.dotted} cx={MARK_CENTER} cy={MARK_CENTER} r="45" />
      <circle className={styles.ringGlow} cx={MARK_CENTER} cy={MARK_CENTER} r="52" />
      <circle className={styles.ring} cx={MARK_CENTER} cy={MARK_CENTER} r="52" />
      <g ref={barsRef} className={styles.bars} transform={CENTER_SHIFT} stroke={`url(#${barId})`}>
        {BAR_INDEXES.map((index) => (
          <line
            key={index}
            y1={-BAR_INNER_RADIUS}
            y2={barEndY(BAR_MIN_LENGTH)}
            transform={`rotate(${angleAt(index, BAR_COUNT)})`}
          />
        ))}
      </g>
      <text className={styles.letters} x="100.8" y="104.5" textAnchor="middle">
        {formatMarkLetters(strings.app.name)}
      </text>
    </svg>
  );
}
