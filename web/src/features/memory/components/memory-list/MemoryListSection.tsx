/**
 * @file MemoryListSection.tsx
 * @description 기억 창(FW-02)의 기억 목록 탭 — 종류와 찾는 말로 거르고, 기억을 넣고 고치고 지웁니다. 거르기 줄은 늘 보이고 목록만 여덟 줄 높이 안에서 스크롤됩니다.
 * @module features/memory/components/memory-list/MemoryListSection
 */

"use client";

import { useState, type ReactNode } from "react";

import { MemoryEditor } from "@/features/memory/components/memory-editor/MemoryEditor";
import { captionKind, filterMemories, formatMonthDay } from "@/features/memory/lib/memoryView";
import {
  MEMORY_FILTERS,
  type MemoryFilter,
  type MemoryItem,
} from "@/features/memory/types/memory";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryListSection.module.css";

type MemoryActions = {
  onAdd: (text: string) => Promise<boolean>;
  onEdit: (memoryId: string, text: string) => Promise<boolean>;
  onDelete: (memoryId: string) => Promise<void>;
};

type MemoryListSectionProps = {
  /** 대답에 쓰는 기억(새로 넣은 것부터) */
  items: readonly MemoryItem[];
  actions: MemoryActions;
};

type MemoryRowProps = {
  item: MemoryItem;
  isEditing: boolean;
  /** 삭제를 한 번 눌러 확인을 기다리는 중인지 */
  isConfirmingDelete: boolean;
  onStartEdit: (memoryId: string | null) => void;
  onAskDelete: (memoryId: string | null) => void;
  actions: MemoryActions;
};

/**
 * 값이 목록 거르기의 낱말인지 확인합니다.
 * @param {string} value - 고른 값
 * @returns {boolean} 거르기의 낱말이면 true
 */
function isMemoryFilter(value: string): value is MemoryFilter {
  return MEMORY_FILTERS.some((filter) => filter === value);
}

/**
 * 기억 한 줄(글, 구분과 날짜)과 수정, 삭제 단추를 그립니다. 고치는 중이면 입력 칸으로 바뀝니다.
 * @param {MemoryRowProps} props - 기억, 고치기와 삭제 확인의 상태, 동작
 * @returns {ReactNode} 기억 한 줄
 */
function MemoryRow({
  item,
  isEditing,
  isConfirmingDelete,
  onStartEdit,
  onAskDelete,
  actions,
}: MemoryRowProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.memory.list;

  if (isEditing) {
    return (
      <li className={styles.editing}>
        <MemoryEditor
          label={strings.memory.editor.editLabel}
          initialText={item.text}
          onSave={(text) => actions.onEdit(item.id, text)}
          onClose={() => onStartEdit(null)}
        />
      </li>
    );
  }

  const caption = t(`memory.list.captions.${captionKind(item)}`, {
    date: formatMonthDay(item.createdAt),
  });

  return (
    <li className={styles.item}>
      <span className={styles.text}>
        {item.text}
        <span className={styles.caption}>{caption}</span>
      </span>
      {!isConfirmingDelete && (
        <>
          <button type="button" className={styles.quietButton} onClick={() => onStartEdit(item.id)}>
            {labels.actions.edit}
          </button>
          <button type="button" className={styles.quietButton} onClick={() => onAskDelete(item.id)}>
            {labels.actions.delete}
          </button>
        </>
      )}
      {isConfirmingDelete && (
        <>
          <button
            type="button"
            className={styles.dangerButton}
            onClick={() => void actions.onDelete(item.id)}
          >
            {labels.actions.confirmDelete}
          </button>
          <button type="button" className={styles.quietButton} onClick={() => onAskDelete(null)}>
            {labels.actions.keep}
          </button>
        </>
      )}
    </li>
  );
}

/**
 * 기억 목록 탭을 그립니다.
 * @param {MemoryListSectionProps} props - 기억과 동작
 * @returns {ReactNode} 거르기 줄, 기억 넣기 칸, 기억 목록
 */
export function MemoryListSection({ items, actions }: MemoryListSectionProps): ReactNode {
  const { strings } = useLocale();
  const [filter, setFilter] = useState<MemoryFilter>("all");
  const [query, setQuery] = useState("");
  const [isAdding, setIsAdding] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const labels = strings.memory.list;
  const visibleItems = filterMemories(items, filter, query);
  const emptyText = items.length === 0 ? labels.empty : labels.noMatch;

  /** 고른 종류로 목록을 거릅니다. */
  const handleFilterChange = (value: string): void => {
    if (isMemoryFilter(value)) {
      setFilter(value);
    }
  };

  /** 지우고 나면 확인 상태를 풉니다. */
  const handleDelete = async (memoryId: string): Promise<void> => {
    setConfirmingId(null);
    await actions.onDelete(memoryId);
  };

  const rowActions: MemoryActions = { ...actions, onDelete: handleDelete };

  return (
    <div className={styles.section}>
      <div className={styles.controls}>
        <select
          className={styles.select}
          aria-label={labels.filterLabel}
          value={filter}
          onChange={(event) => handleFilterChange(event.target.value)}
        >
          {MEMORY_FILTERS.map((option) => (
            <option key={option} value={option}>
              {labels.filters[option]}
            </option>
          ))}
        </select>
        <input
          type="search"
          className={styles.search}
          aria-label={labels.searchLabel}
          placeholder={labels.searchLabel}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <button
          type="button"
          className={styles.button}
          disabled={isAdding}
          onClick={() => setIsAdding(true)}
        >
          {labels.addButton}
        </button>
      </div>

      {isAdding && (
        <div className={styles.adding}>
          <MemoryEditor
            label={strings.memory.editor.addLabel}
            onSave={actions.onAdd}
            onClose={() => setIsAdding(false)}
          />
        </div>
      )}

      {visibleItems.length === 0 && <p className={styles.empty}>{emptyText}</p>}
      {visibleItems.length > 0 && (
        <ul className={styles.list}>
          {visibleItems.map((item) => (
            <MemoryRow
              key={item.id}
              item={item}
              isEditing={editingId === item.id}
              isConfirmingDelete={confirmingId === item.id}
              onStartEdit={setEditingId}
              onAskDelete={setConfirmingId}
              actions={rowActions}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
