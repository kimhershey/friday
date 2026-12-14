/**
 * @file PendingList.tsx
 * @description 기억 창(FW-02)의 확인 대기 탭 — 외부 자료에서 나온 기억을 쓰기로 하거나 지웁니다.
 * @module features/memory/components/pending-list/PendingList
 *
 * 지우기는 기억 목록과 같이 한 번 더 눌러 확인합니다. 안내 글은 늘 보이고 카드 목록만 기억 목록과 같은 높이 안에서 스크롤됩니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatMonthDayClock } from "@/features/memory/lib/memoryView";
import type { MemoryItem } from "@/features/memory/types/memory";
import { useLocale } from "@/i18n/useLocale";

import styles from "./PendingList.module.css";

type PendingListProps = {
  /** 확인을 기다리는 기억(새로 넣은 것부터) */
  items: readonly MemoryItem[];
  onConfirm: (memoryId: string) => Promise<void>;
  onDelete: (memoryId: string) => Promise<void>;
};

/**
 * 확인을 기다리는 기억을 카드로 그립니다.
 * @param {PendingListProps} props - 기억과 동작
 * @returns {ReactNode} 안내와 카드 목록
 */
export function PendingList({ items, onConfirm, onDelete }: PendingListProps): ReactNode {
  const { strings, t } = useLocale();
  // 지우기를 한 번 눌러 확인을 기다리는 기억. 없으면 null
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const labels = strings.memory.pending;

  /** 확인까지 눌렀을 때 지우고 확인 상태를 풉니다. */
  const handleDelete = async (memoryId: string): Promise<void> => {
    setConfirmingId(null);
    await onDelete(memoryId);
  };

  return (
    <div className={styles.section}>
      <p className={styles.note}>{labels.note}</p>
      {items.length === 0 && <p className={styles.empty}>{labels.empty}</p>}
      {items.length > 0 && (
        <ul className={styles.list}>
          {items.map((item) => {
            const origin = pickLabel(labels.origins, item.origin ?? "", labels.origins.fallback);
            const caption = t("memory.pending.caption", {
              origin,
              time: formatMonthDayClock(item.createdAt),
            });
            const isConfirmingDelete = confirmingId === item.id;
            return (
              <li key={item.id} className={styles.card}>
                <p className={styles.text}>{item.text}</p>
                <p className={styles.caption}>{caption}</p>
                <div className={styles.actions}>
                  <button type="button" className={styles.button} onClick={() => void onConfirm(item.id)}>
                    {labels.actions.confirm}
                  </button>
                  {!isConfirmingDelete && (
                    <button
                      type="button"
                      className={styles.quietButton}
                      onClick={() => setConfirmingId(item.id)}
                    >
                      {labels.actions.delete}
                    </button>
                  )}
                  {isConfirmingDelete && (
                    <>
                      <button
                        type="button"
                        className={styles.dangerButton}
                        onClick={() => void handleDelete(item.id)}
                      >
                        {labels.actions.confirmDelete}
                      </button>
                      <button
                        type="button"
                        className={styles.quietButton}
                        onClick={() => setConfirmingId(null)}
                      >
                        {labels.actions.keep}
                      </button>
                    </>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
