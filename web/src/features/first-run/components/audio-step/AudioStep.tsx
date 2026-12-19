/**
 * @file AudioStep.tsx
 * @description 첫 설정의 마이크와 스피커 단계 — 마이크로 소리가 들어오는지 보이고, 장치를 고르고, 시험 소리를 내고, 호출어를 불러 보게 합니다(UI-18). 호출어 모델을 준비하는 중이면 그렇다고 알리고, 불러 보면서 호출어 문턱을 맞출 수 있게 합니다.
 * @module features/first-run/components/audio-step/AudioStep
 */

"use client";

import { useId, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useAudioDevices } from "@/features/first-run/hooks/useAudioDevices";
import {
  deviceLabel,
  deviceOptions,
  microphoneState,
  microphoneTone,
} from "@/features/first-run/lib/audioView";
import type { RowTone } from "@/features/first-run/lib/setupView";
import { WAKE_TRIAL_TARGET, type AudioDeviceKind } from "@/features/first-run/types/audio";
import { WakeTuningRows } from "@/features/settings/components/voice-tab/WakeTuningRows";
import { useListeningSettings } from "@/features/settings/hooks/useListeningSettings";
import { wakeReadinessToShow } from "@/features/settings/lib/listening";
import { useLocale } from "@/i18n/useLocale";

import styles from "./AudioStep.module.css";

/** 호출어 준비가 끝난 것이 곧 보이게 듣기 설정을 다시 읽는 간격(밀리초). */
const LISTENING_REFRESH_MS = 2_000;

const TONE_CLASSES: Readonly<Record<RowTone, string>> = {
  ok: styles.toneOk,
  warn: styles.toneWarn,
  muted: styles.toneMuted,
  plain: "",
};

type DeviceSelectProps = {
  /** 고르는 칸의 id. 이름표와 잇습니다. */
  id: string;
  /** 고를 수 있는 장치의 이름 */
  names: string[];
  /** 지금 쓰는 장치. 빈 글이면 기본 장치 */
  current: string;
  /** 기본 장치의 이름표 */
  defaultLabel: string;
  /** 고를 수 없는 동안 true */
  isDisabled: boolean;
  /** 장치를 골랐을 때 */
  onSelect: (name: string) => void;
};

/**
 * 장치를 고르는 칸을 그립니다. 맨 위는 운영체제의 기본 장치입니다.
 * @param {DeviceSelectProps} props - 장치의 목록, 지금 쓰는 장치, 골랐을 때의 동작
 * @returns {ReactNode} 고르는 칸
 */
function DeviceSelect(props: DeviceSelectProps): ReactNode {
  const { id, names, current, defaultLabel, isDisabled, onSelect } = props;
  return (
    <select
      id={id}
      className={styles.select}
      value={current}
      disabled={isDisabled}
      onChange={(event) => onSelect(event.target.value)}
    >
      <option value="">{defaultLabel}</option>
      {deviceOptions(names, current).map((name) => (
        <option key={name} value={name}>
          {deviceLabel(name)}
        </option>
      ))}
    </select>
  );
}

type AudioStepProps = {
  /** 호출어를 알아들은 횟수(0~3) */
  wakeCount: number;
};

/**
 * 마이크와 스피커 단계를 그립니다.
 * @param {AudioStepProps} props - 호출어를 알아들은 횟수
 * @returns {ReactNode} 마이크 줄, 스피커 줄, 호출어를 불러 보는 칸(준비 상태, 말소리 문턱과 호출어 일치의 줄 포함)
 */
export function AudioStep({ wakeCount }: AudioStepProps): ReactNode {
  const { strings } = useLocale();
  const view = useAudioDevices();
  const listening = useListeningSettings(LISTENING_REFRESH_MS);
  const idPrefix = useId();
  const labels = strings.firstRun.audio;
  const { devices } = view;
  const inputId = `${idPrefix}-input`;
  const outputId = `${idPrefix}-output`;

  const state = microphoneState(devices, view.hasHeard);
  const isReady = devices !== null && devices.availability === "ready";
  const isLocked = !isReady || view.isSelecting;
  const wakeSlots = Array.from({ length: WAKE_TRIAL_TARGET }, (_unused, index) => index);
  const wakeKey = String(wakeCount);

  // 호출어 모델을 내려받는 중이거나 읽지 못했으면 불러도 세어지지 않습니다. 진행 글 대신 그 까닭을 적습니다.
  const readiness = wakeReadinessToShow(listening.settings);
  let wakeText = pickLabel(labels.wake.progress, wakeKey, "");
  let wakeTextClass = styles.cardText;
  if (readiness === "preparing") {
    wakeText = labels.wake.preparing;
  }
  if (readiness === "failed") {
    wakeText = labels.wake.failed;
    wakeTextClass = `${styles.cardText} ${styles.toneWarn}`;
  }
  const listeningLabels = strings.settings.voice.listening;

  /** 장치를 바꿉니다. */
  const select = (kind: AudioDeviceKind) => (name: string) => view.select(kind, name);

  return (
    <div>
      <div className={`${styles.row} ${styles.rowFirst}`}>
        <label className={styles.label} htmlFor={inputId}>
          {labels.microphone}
        </label>
        <span className={`${styles.state} ${TONE_CLASSES[microphoneTone(state)]}`} role="status">
          {labels.microphoneStates[state]}
        </span>
        <DeviceSelect
          id={inputId}
          names={devices?.inputs ?? []}
          current={devices?.input ?? ""}
          defaultLabel={labels.defaultDevice}
          isDisabled={isLocked}
          onSelect={select("input")}
        />
      </div>

      <div className={styles.row}>
        <label className={styles.label} htmlFor={outputId}>
          {labels.speaker}
        </label>
        <button
          type="button"
          className={styles.quietButton}
          disabled={!isReady || view.isPlaying}
          onClick={view.playTestTone}
        >
          {view.isPlaying ? labels.testTonePlaying : labels.testTone}
        </button>
        <DeviceSelect
          id={outputId}
          names={devices?.outputs ?? []}
          current={devices?.output ?? ""}
          defaultLabel={labels.defaultDevice}
          isDisabled={isLocked}
          onSelect={select("output")}
        />
      </div>

      {view.noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.firstRun.notices, view.noticeCode, strings.firstRun.notices.fallback)}
        </p>
      )}

      <div className={styles.card}>
        <p className={styles.cardTitle}>{labels.wake.title}</p>
        <div
          className={styles.slots}
          role="img"
          aria-label={pickLabel(labels.wake.heard, wakeKey, "")}
        >
          {wakeSlots.map((slot) => (
            <span
              key={slot}
              className={slot < wakeCount ? `${styles.slot} ${styles.slotFilled}` : styles.slot}
            />
          ))}
        </div>
        <p className={wakeTextClass} aria-live="polite">
          {wakeText}
        </p>

        {/* 불러 보면서 바로 맞출 수 있게 호출어 문턱을 여기에도 둡니다. 설정 창의 음성 탭과 같은 값입니다. */}
        {listening.settings !== null && (
          <div className={styles.tuning}>
            <WakeTuningRows view={listening} />
            <p className={styles.tuningHint}>{labels.wake.tuningHint}</p>
          </div>
        )}
        {listening.noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(
              listeningLabels.notices,
              listening.noticeCode,
              listeningLabels.notices.fallback,
            )}
          </p>
        )}
      </div>
    </div>
  );
}
