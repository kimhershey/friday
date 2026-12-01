/**
 * @file SystemPanel.tsx
 * @description 주 화면(HD-03)의 시스템 판 — 인터넷에 닿는지와 구성 요소가 떠 있는지 보여 줍니다.
 * @module features/hud/components/system-panel/SystemPanel
 *
 * GPU 메모리, 모델 줄은 해당 기능을 만드는 단계에서 이 판에 더합니다.
 */

"use client";

import type { ReactNode } from "react";

import { Panel } from "@/common/components/panel/Panel";
import { useSystemStatus, type SystemStatusView } from "@/features/hud/hooks/useSystemStatus";
import { summarizeSystemStatus } from "@/features/hud/lib/systemStatus";
import type { ComponentState, InternetState } from "@/features/hud/types/systemStatus";
import type { Translate } from "@/i18n/types";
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
 * 시스템 판을 그립니다. 구성 요소별 상태를 색과 글자로 함께 적습니다.
 * @returns {ReactNode} 시스템 판
 */
export function SystemPanel(): ReactNode {
  const { strings, t } = useLocale();
  const view = useSystemStatus();
  const labels = strings.hud.system;
  const summary = buildSummary(view, t);
  const components = view.status?.components ?? [];
  // 상태를 받기 전이거나 받지 못했으면 인터넷도 알 수 없습니다.
  const internet: InternetState = view.status?.internet ?? "unknown";

  return (
    <Panel titleId={TITLE_ID} title={labels.title}>
      <div className={styles.summaryRow} role="status">
        <span className={styles.label}>{labels.internetLabel}</span>
        <span className={INTERNET_CLASS_NAMES[internet]}>{labels.internet[internet]}</span>
      </div>
      <div className={styles.followingRow} role="status">
        <span className={styles.label}>{labels.componentsLabel}</span>
        <span className={summary.className}>{summary.text}</span>
      </div>
      <ul className={styles.list}>
        {components.map((component) => (
          <li key={component.id} className={styles.row}>
            <span className={styles.label}>{labels.components[component.id]}</span>
            <span className={STATE_CLASS_NAMES[component.state]}>
              {labels.states[component.state]}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
