/**
 * @file WakeTuningRows.tsx
 * @description 호출어 문턱을 고르는 두 줄 — 말소리 문턱(미는 칸)과 호출어 일치(고르는 칸)입니다. 설정 창의 음성 탭과 첫 설정 화면의 호출어를 불러 보는 칸이 함께 씁니다(UI-06, UI-18).
 * @module features/settings/components/voice-tab/WakeTuningRows
 */

"use client";

import { useState, type ReactNode } from "react";

import {
  RangeRow,
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import { isWakeMatch } from "@/features/settings/lib/listening";
import { WAKE_MATCHES } from "@/features/settings/types/listening";
import { useLocale } from "@/i18n/useLocale";

/** 값을 볼 수 없을 때 고르는 칸에 놓는 빈 값. */
const UNKNOWN_VALUE = "";
/** 문턱(0~1)을 미는 칸의 눈금(1~100)으로 옮기는 배수. 0.01 단위로 고릅니다. */
const STEPS_PER_UNIT = 100;

/** 미는 칸의 눈금을 문턱으로 바꿉니다. */
function toThreshold(step: number): number {
  return Math.round(step) / STEPS_PER_UNIT;
}

/** 문턱을 미는 칸의 눈금으로 바꿉니다. */
function toStep(threshold: number): number {
  return Math.round(threshold * STEPS_PER_UNIT);
}

type WakeTuningRowsProps = {
  /** 듣기 설정과 그것을 바꾸는 동작 */
  view: ListeningSettingsView;
};

/**
 * 말소리 문턱과 호출어 일치의 줄을 그립니다. 고르면 바로 저장하고, 호스트 에이전트를 다시 띄우지 않고 따릅니다.
 * @param {WakeTuningRowsProps} props - 듣기 설정과 동작
 * @returns {ReactNode} 문턱 줄과 일치 줄. 값을 받기 전에는 아무것도 그리지 않습니다.
 */
export function WakeTuningRows({ view }: WakeTuningRowsProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.settings.voice.listening;
  const { settings } = view;
  // 미는 동안의 눈금. 손을 떼면 저장하고 비웁니다.
  const [previewStep, setPreviewStep] = useState<number | null>(null);

  if (settings === null) {
    return null;
  }

  // 호스트 에이전트가 값을 알려 줄 때만 고를 수 있습니다. 아니면 "확인 안 됨" 하나만 놓습니다.
  const isReady = settings.availability === "ready";
  const unknownOption: SelectOption = { value: UNKNOWN_VALUE, label: labels.unknown };

  let matchOptions: SelectOption[] = [unknownOption];
  if (isReady) {
    matchOptions = WAKE_MATCHES.map((level) => ({
      value: level,
      label: labels.matchLevels[level],
    }));
  }
  const matchValue = isReady ? (settings.wakeMatch ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;
  const threshold = isReady ? settings.speechThreshold : null;

  /** 고른 호출어 일치를 저장합니다. */
  const changeMatch = (value: string): void => {
    if (isWakeMatch(value)) {
      view.change({ wakeMatch: value });
    }
  };

  /** 손을 뗀 문턱을 저장합니다. 그대로면 보내지 않습니다. */
  const commitThreshold = (step: number): void => {
    setPreviewStep(null);
    const chosen = toThreshold(step);
    if (threshold === null || chosen === threshold) {
      return;
    }
    view.change({ speechThreshold: chosen });
  };

  /** 문턱 옆에 보이는 글. 세 단계의 감도와 같으면 그 이름을 붙입니다. */
  const thresholdText = (step: number): string => {
    const value = toThreshold(step).toFixed(2);
    const preset = previewStep === null ? settings.wakeSensitivity : null;
    return preset === null
      ? value
      : t("settings.voice.listening.thresholdPreset", {
          value,
          preset: labels.sensitivityLevels[preset],
        });
  };

  const { speechThresholdRange: range } = settings;
  const thresholdRow =
    threshold === null ? (
      <SelectRow
        label={labels.speechThreshold}
        value={UNKNOWN_VALUE}
        options={[unknownOption]}
        isDisabled
        onChange={() => undefined}
      />
    ) : (
      <RangeRow
        label={labels.speechThreshold}
        valueText={thresholdText(previewStep ?? toStep(threshold))}
        value={previewStep ?? toStep(threshold)}
        range={{ min: toStep(range.min), max: toStep(range.max) }}
        onPreview={setPreviewStep}
        onCommit={commitThreshold}
      />
    );

  return (
    <>
      {thresholdRow}
      <SelectRow
        label={labels.wakeMatch}
        value={matchValue}
        options={matchOptions}
        isDisabled={!isReady}
        onChange={changeMatch}
      />
    </>
  );
}
