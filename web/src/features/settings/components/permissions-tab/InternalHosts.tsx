/**
 * @file InternalHosts.tsx
 * @description 설정 창의 권한 탭 — 웹 도구가 열어도 되는 내부 주소를 보이고, 더하고 뺍니다(시안 WSettings).
 * @module features/settings/components/permissions-tab/InternalHosts
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { findHostProblem } from "@/features/settings/lib/permissionSettings";
import type {
  HostDraftProblem,
  PermissionSettings,
} from "@/features/settings/types/permissionSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./PermissionsTab.module.css";

type InternalHostsProps = {
  /** 지금의 권한 설정 */
  settings: PermissionSettings;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 주소를 더합니다. 더해졌으면 true */
  onAdd: (host: string) => Promise<boolean>;
  /** 주소를 뺍니다. */
  onRemove: (host: string) => void;
};

/**
 * 내부 주소의 목록과 더하는 칸을 그립니다.
 * @param {InternalHostsProps} props - 설정, 상태, 더하고 빼는 함수
 * @returns {ReactNode} 설명, 주소 목록, 더하는 칸
 */
export function InternalHosts({
  settings,
  isSaving,
  onAdd,
  onRemove,
}: InternalHostsProps): ReactNode {
  const { strings, t } = useLocale();
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<HostDraftProblem | null>(null);
  const inputId = useId();
  const labels = strings.settings.permissions.hosts;
  const hasHosts = settings.fixedInternalHosts.length + settings.internalHosts.length > 0;

  /** 고쳐 적기 시작하면 지난 알림을 지웁니다. */
  const changeDraft = (text: string): void => {
    setDraft(text);
    setProblem(null);
  };
  /** 적은 주소를 확인하고 더합니다. 더해지면 칸을 비웁니다. */
  const add = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const found = findHostProblem(draft, settings);
    setProblem(found);
    if (found !== null) {
      return;
    }
    const isAdded = await onAdd(draft);
    if (isAdded) {
      setDraft("");
    }
  };

  return (
    <section className={styles.hosts} aria-label={labels.title}>
      <p className={styles.hostsTitle}>{labels.title}</p>
      <p className={styles.hint}>{labels.hint}</p>

      {!hasHosts && <p className={styles.hint}>{labels.empty}</p>}
      {hasHosts && (
        <ul className={styles.hostList}>
          {settings.fixedInternalHosts.map((host) => (
            <li key={`fixed-${host}`} className={styles.host}>
              <span className={styles.hostName}>{host}</span>
              <span className={styles.fixed}>{labels.fixed}</span>
            </li>
          ))}
          {settings.internalHosts.map((host) => (
            <li key={host} className={styles.host}>
              <span className={styles.hostName}>{host}</span>
              <button
                type="button"
                className={styles.button}
                disabled={isSaving}
                aria-label={t("settings.permissions.hosts.removeLabel", { host })}
                onClick={() => onRemove(host)}
              >
                {labels.remove}
              </button>
            </li>
          ))}
        </ul>
      )}

      <form className={styles.addForm} onSubmit={(event) => void add(event)} noValidate>
        <label className={styles.addLabel} htmlFor={inputId}>
          {labels.inputLabel}
        </label>
        <div className={styles.addLine}>
          <input
            id={inputId}
            type="text"
            className={styles.input}
            value={draft}
            placeholder={labels.placeholder}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={problem !== null}
            onChange={(event) => changeDraft(event.target.value)}
          />
          <button type="submit" className={styles.button} disabled={isSaving}>
            {labels.add}
          </button>
        </div>
        {problem !== null && (
          <p className={styles.problem} role="alert">
            {labels.problems[problem]}
          </p>
        )}
      </form>
    </section>
  );
}
