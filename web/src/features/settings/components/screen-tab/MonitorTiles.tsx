/**
 * @file MonitorTiles.tsx
 * @description 설정 창의 화면 탭 — 마크를 띄울 모니터를 번호가 적힌 모니터 그림에서 고르는 줄입니다(시안 3판, UX-03).
 * @module features/settings/components/screen-tab/MonitorTiles
 */

"use client";

import { useId, type CSSProperties, type ReactNode } from "react";

import styles from "./ScreenTab.module.css";

/** 모니터 그림의 높이(px)와, 가로세로 비율에 따라 정하는 너비의 한도(px). */
const TILE_HEIGHT = 40;
const TILE_MIN_WIDTH = 30;
const TILE_MAX_WIDTH = 84;
/** 크기를 모르는 모니터에 쓰는 가로세로 비율(16:9). */
const DEFAULT_ASPECT = 16 / 9;

export type MonitorTile = {
  /** 저장하는 값 */
  value: string;
  /** 모니터의 이름과 크기를 적은 글 */
  label: string;
  /** 모니터의 가로세로 비율(가로/세로). 크기를 모르면 null */
  aspect: number | null;
};

type MonitorTilesProps = {
  /** 줄의 이름 */
  label: string;
  /** 고를 수 있는 모니터. 주 모니터가 먼저 */
  tiles: readonly MonitorTile[];
  /** 지금 고른 값 */
  value: string;
  /** 모니터를 골랐을 때 */
  onChange: (value: string) => void;
};

/**
 * 모니터 그림의 너비를 가로세로 비율에서 셈합니다. 너무 좁거나 넓으면 한도에 맞춥니다.
 * @param {number | null} aspect - 가로세로 비율. 모르면 null
 * @returns {number} 너비(px)
 */
function tileWidthOf(aspect: number | null): number {
  const width = Math.round(TILE_HEIGHT * (aspect ?? DEFAULT_ASPECT));
  return Math.min(Math.max(width, TILE_MIN_WIDTH), TILE_MAX_WIDTH);
}

/**
 * 모니터를 고르는 그림 줄을 그립니다. 그림에는 번호를 적고, 고른 모니터의 이름과 크기를 아래에 적습니다.
 * @param {MonitorTilesProps} props - 줄의 이름, 모니터들, 고른 값, 고르는 함수
 * @returns {ReactNode} 그림 줄
 */
export function MonitorTiles({ label, tiles, value, onChange }: MonitorTilesProps): ReactNode {
  const groupName = useId();
  const chosen = tiles.find((tile) => tile.value === value);

  return (
    <fieldset className={styles.choiceGroup}>
      <legend className={styles.choiceLegend}>{label}</legend>
      <div className={styles.monitorRow}>
        <div className={styles.monitors}>
          {tiles.map((tile, index) => {
            const tileStyle: CSSProperties = { width: tileWidthOf(tile.aspect), height: TILE_HEIGHT };
            return (
              <label key={tile.value} className={styles.monitor} style={tileStyle} title={tile.label}>
                <input
                  className={styles.choiceInput}
                  type="radio"
                  name={groupName}
                  value={tile.value}
                  aria-label={tile.label}
                  checked={value === tile.value}
                  onChange={() => onChange(tile.value)}
                />
                <span aria-hidden="true">{index + 1}</span>
              </label>
            );
          })}
        </div>
        {chosen !== undefined && <span className={styles.monitorName}>{chosen.label}</span>}
      </div>
    </fieldset>
  );
}
