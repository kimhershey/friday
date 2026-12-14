/**
 * @file SystemPanel.tsx
 * @description 주 화면(HD-03)의 시스템 판 — 운영 모드, GPU 메모리, 대화 모델, 인터넷, 구성 요소의 상태를 보여 줍니다.
 * @module features/hud/components/system-panel/SystemPanel
 */

"use client";

import type { ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { Panel } from "@/common/components/panel/Panel";
import { GpuMemoryGauge } from "@/features/hud/components/gpu-memory-gauge/GpuMemoryGauge";
import { useSystemStatus, type SystemStatusView } from "@/features/hud/hooks/useSystemStatus";
import { summarizeSystemStatus } from "@/features/hud/lib/systemStatus";
import type {
  ComponentState,
  InternetState,
  MainModel,
} from "@/features/hud/types/systemStatus";
import type { LocaleStrings, Translate } from "@/i18n/types";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SystemPanel.module.css";

const TITLE_ID = "hud-system-panel-title";

const STATE_CLASS_NAMES: Readonly<Record<ComponentState, string>> = {
  ok: styles.stateOk,
  down: styles.stateDown,
  unknown: styles.stateUnknown,
};

const INTERNET_CLASS_NAMES: Readonly<Record<InternetState, string>> = {
  online: styles.stateOk,
  offline: styles.stateDown,
  unknown: styles.stateUnknown,
};

type Summary = {
  text: string;
  className: string;
};

/**
 * 제목 줄 아래에 보일 한 줄 요약을 고릅니다.
 * @param {SystemStatusView} view - 상태를 가져온 결과
 * @param {Translate} t - 번역 함수
 * @returns {Summary} 요약 문장과 색
 */
function buildSummary(view: SystemStatusView, t: Translate): Summary {
  if (view.isLoading) {
    return { text: t("hud.system.summary.loading"), className: styles.stateUnknown };
  }
  if (view.hasFailed || view.status === null) {
    return { text: t("hud.system.summary.failed"), className: styles.stateDown };
  }

  const summary = summarizeSystemStatus(view.status);
  if (summary.isAllOk) {
    const text = t("hud.system.summary.allOk", { count: summary.okCount });
    return { text, className: styles.stateOk };
  }
  const text = t("hud.system.summary.someDown", { count: summary.attentionCount });
  return { text, className: styles.stateDown };
}

/**
 * 모델 줄에 적을 글자를 고릅니다.
 * @param {MainModel} model - 대화 자리의 모델
 * @param {LocaleStrings["hud"]["system"]["model"]} labels - 모델 줄의 문구
 * @returns {Summary} 모델의 이름, 또는 비어 있거나 모른다는 말
 */
function buildModelText(
  model: MainModel,
  labels: LocaleStrings["hud"]["system"]["model"],
): Summary {
  if (model.state === "assigned") {
    return { text: model.name, className: styles.modelName };
  }
  return { text: labels[model.state], className: styles.stateUnknown };
}

/**
 * 시스템 판을 그립니다. 구성 요소별 상태를 색과 글자로 함께 적습니다.
 * @returns {ReactNode} 시스템 판
 */
export function SystemPanel(): ReactNode {
  const { strings, t } = useLocale();
  const view = useSystemStatus();
  const labels = strings.hud.system;
  const summary = buildSummary(view, t);
  const components = view.status?.components ?? [];
  // 상태를 받기 전이거나 받지 못했으면 인터넷도, 운영 모드와 모델도 알 수 없습니다.
  const internet: InternetState = view.status?.internet ?? "unknown";
  const operatingMode = view.status?.operatingMode ?? "unknown";
  const modeLabel = operatingMode === "unknown" ? undefined : labels.mode[operatingMode];
  const model = buildModelText(view.status?.mainModel ?? { state: "unknown" }, labels.model);

  return (
    <Panel titleId={TITLE_ID} title={labels.title} icon="cpu" aside={modeLabel}>
      <GpuMemoryGauge memory={view.status?.gpuMemory ?? null} />
      <div className={styles.summaryRow}>
        <span className={styles.label}>
          <Icon name="box" size={14} />
          {labels.modelLabel}
        </span>
        <span className={model.className}>{model.text}</span>
      </div>
      <div className={styles.followingRow} role="status">
        <span className={styles.label}>
          <Icon name="globe" size={14} />
          {labels.internetLabel}
        </span>
        <span className={`${styles.state} ${INTERNET_CLASS_NAMES[internet]}`}>
          <span className={styles.dot} aria-hidden="true" />
          {labels.internet[internet]}
        </span>
      </div>
      <div className={styles.followingRow} role="status">
        <span className={styles.label}>
          <Icon name="layers" size={14} />
          {labels.componentsLabel}
        </span>
        <span className={`${styles.state} ${summary.className}`}>
          <span className={styles.dot} aria-hidden="true" />
          {summary.text}
        </span>
      </div>
      <ul className={styles.list}>
        {components.map((component) => (
          <li key={component.id} className={styles.row}>
            <span className={styles.label}>{labels.components[component.id]}</span>
            <span className={`${styles.state} ${STATE_CLASS_NAMES[component.state]}`}>
              <span className={styles.dot} aria-hidden="true" />
              {labels.states[component.state]}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
