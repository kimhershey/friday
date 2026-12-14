/**
 * @file GpuMemoryGauge.tsx
 * @description 시스템 판의 GPU 메모리 — 쓰는 비율을 굵은 고리로, 쓰는 양과 전체, 남은 양을 글자로 보입니다(시안 3판).
 * @module features/hud/components/gpu-memory-gauge/GpuMemoryGauge
 */

import type { ReactNode } from "react";

import { toGpuGauge } from "@/features/hud/lib/systemOverview";
import type { GpuMemory } from "@/features/hud/types/systemStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./GpuMemoryGauge.module.css";

const SIZE = 64;
const CENTER = SIZE / 2;
const RADIUS = 26;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

type GpuMemoryGaugeProps = {
  /** GPU 메모리. 재지 못했거나 알 수 없으면 null */
  memory: GpuMemory | null;
};

/**
 * GPU 메모리의 고리와 값을 그립니다. 값을 모르면 빈 고리와 "확인 안 됨"을 보입니다.
 * @param {GpuMemoryGaugeProps} props - GPU 메모리
 * @returns {ReactNode} 고리와 값
 */
export function GpuMemoryGauge({ memory }: GpuMemoryGaugeProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.hud.system.gpu;
  const gauge = memory === null ? null : toGpuGauge(memory);

  // 고리에서 채울 길이. 값을 모르면 채우지 않습니다.
  const filled = gauge === null ? 0 : gauge.ratio * CIRCUMFERENCE;
  const dashArray = `${filled} ${CIRCUMFERENCE - filled}`;
  const ringLabel =
    gauge === null ? labels.unknownAria : t("hud.system.gpu.aria", { percent: gauge.percent });
  const centerText = gauge === null ? labels.unknownMark : `${gauge.percent}%`;

  return (
    <div className={styles.gauge}>
      <svg
        className={styles.ring}
        width={SIZE}
        height={SIZE}
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        role="img"
        aria-label={ringLabel}
      >
        <circle className={styles.track} cx={CENTER} cy={CENTER} r={RADIUS} />
        {/* 채울 것이 없으면 그리지 않습니다(둥근 끝이 점으로 남지 않게). */}
        {filled > 0 && (
          <circle
            className={styles.fill}
            cx={CENTER}
            cy={CENTER}
            r={RADIUS}
            strokeDasharray={dashArray}
            transform={`rotate(-90 ${CENTER} ${CENTER})`}
          />
        )}
        <text className={styles.percent} x={CENTER} y={CENTER + 4.5} textAnchor="middle">
          {centerText}
        </text>
      </svg>
      <div>
        <div className={styles.label}>{labels.label}</div>
        {gauge === null ? (
          <div className={styles.unknown}>{labels.unknown}</div>
        ) : (
          <>
            <div className={styles.value}>
              {gauge.usedGb}{" "}
              <span className={styles.total}>
                {t("hud.system.gpu.total", { total: gauge.totalGb })}
              </span>
            </div>
            <div className={styles.free}>{t("hud.system.gpu.free", { free: gauge.freeGb })}</div>
          </>
        )}
      </div>
    </div>
  );
}
