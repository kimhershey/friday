/**
 * @file VoiceTab.tsx
 * @description 설정 창의 음성 탭 — 쓸 마이크와 스피커, 프라이데이가 말하는 속도와 음량을 고릅니다(시안 WSettings). 다른 줄은 그 기능을 만드는 단계에서 더합니다.
 * @module features/settings/components/voice-tab/VoiceTab
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useAudioDevices } from "@/features/first-run/hooks/useAudioDevices";
import { deviceLabel, deviceOptions } from "@/features/first-run/lib/audioView";
import type { AudioDeviceKind } from "@/features/first-run/types/audio";
import {
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import { useListeningSettings } from "@/features/settings/hooks/useListeningSettings";
import { useLocale } from "@/i18n/useLocale";

import { ListeningRows } from "./ListeningRows";
import { OtherSoundsRow } from "./OtherSoundsRow";
import { SpeechEndRow } from "./SpeechEndRow";
import { SpeechStyleRows } from "./SpeechStyleRows";
import styles from "./VoiceTab.module.css";

/**
 * 음성 탭을 그립니다.
 * @returns {ReactNode} 마이크 줄, 스피커 줄, 호출어 감도와 이어서 듣는 시간의 줄, 말 끝 판단의 줄, 말하는 속도와 음량의 줄, 다른 소리를 낮출지의 줄, 설명
 */
export function VoiceTab(): ReactNode {
  const { strings } = useLocale();
  const view = useAudioDevices();
  const listening = useListeningSettings();
  const labels = strings.settings.voice;
  const { devices } = view;

  // 호스트 에이전트가 쥔 설정(듣기, 다른 소리 낮추기)과 백엔드가 쥔 설정(말하는 방식)의 줄. 시안의 순서대로 놓습니다.
  const voiceRows = (
    <>
      <ListeningRows view={listening} />
      <SpeechEndRow view={listening} />
      <SpeechStyleRows>
        <OtherSoundsRow view={listening} />
      </SpeechStyleRows>
    </>
  );

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(strings.firstRun.notices, view.noticeCode, strings.firstRun.notices.fallback)}
    </p>
  );

  if (devices === null) {
    return (
      <div>
        {view.noticeCode === null && <p className={styles.hint}>{labels.loading}</p>}
        {notice}
        {voiceRows}
      </div>
    );
  }

  const isReady = devices.availability === "ready";
  const isLocked = !isReady || view.isSelecting;

  /** 고르는 칸에 넣을 장치를 만듭니다. 맨 위는 운영체제의 기본 장치입니다. */
  const options = (names: string[], current: string): SelectOption[] => [
    { value: "", label: labels.defaultDevice },
    ...deviceOptions(names, current).map((name) => ({ value: name, label: deviceLabel(name) })),
  ];
  /** 장치를 바꿉니다. */
  const select = (kind: AudioDeviceKind) => (name: string) => view.select(kind, name);

  return (
    <div>
      <SelectRow
        label={labels.microphone}
        value={devices.input}
        options={options(devices.inputs, devices.input)}
        isDisabled={isLocked}
        onChange={select("input")}
      />
      <SelectRow
        label={labels.speaker}
        value={devices.output}
        options={options(devices.outputs, devices.output)}
        isDisabled={isLocked}
        onChange={select("output")}
      />
      {devices.availability !== "ready" && (
        <p className={styles.hint} role="status">
          {labels.unavailable[devices.availability]}
        </p>
      )}
      {voiceRows}
      <p className={styles.hint}>{labels.order}</p>
      {notice}
    </div>
  );
}
