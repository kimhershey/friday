/**
 * @file ImportForm.tsx
 * @description 모델 창(FW-01)의 가져오기 양식 — 이 PC의 모델 파일을 골라 이름과 종류를 적고 올립니다.
 * @module features/models/components/import-form/ImportForm
 */

"use client";

import {
  useEffect,
  useId,
  useState,
  type ChangeEvent,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
} from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useModelImport } from "@/features/models/hooks/useModelImport";
import {
  baseCandidates,
  baseNameOfFile,
  formatOfFile,
  needsBaseModel,
} from "@/features/models/lib/modelsView";
import { requestBundleVersions } from "@/features/models/services/evalsClient";
import {
  MODEL_KINDS,
  type ModelFormat,
  type ModelItem,
  type ModelKind,
} from "@/features/models/types/models";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ImportForm.module.css";

/** 받는 파일의 확장자. 형식은 확장자로 정합니다. */
const ACCEPTED_FILES = ".gguf,.safetensors,.onnx";
const MAX_NAME_CHARACTERS = 200;
const DEFAULT_KIND: ModelKind = "chat";
/** 어댑터는 언제나 학습한 결과물입니다. */
const TRAINED_ONLY_KIND: ModelKind = "adapter";
/** "학습에 쓴 묶음"을 적지 않았을 때의 고르기 값. */
const NO_DATASET = "";
/** 바탕 모델을 고르지 않았을 때의 고르기 값. */
const NO_BASE = "";

type ImportFormProps = {
  /** 등록부의 모델. 어댑터를 얹을 바탕 모델을 여기서 고릅니다. */
  models: readonly ModelItem[];
  /** 등록부가 바뀌었을 때 부르는 함수(목록을 다시 가져옵니다) */
  onChanged: () => Promise<void>;
  /** 양식을 닫습니다. */
  onClose: () => void;
};

type ChosenFile = {
  file: File;
  /** 확장자로 정한 형식. 받지 않는 확장자면 null */
  modelFormat: ModelFormat | null;
};

/**
 * 가져오기 양식을 그립니다.
 * @param {ImportFormProps} props - 등록부의 모델, 목록 다시 가져오기, 닫기
 * @returns {ReactNode} 가져오기 양식
 */
export function ImportForm({ models, onChanged, onClose }: ImportFormProps): ReactNode {
  const { strings, t } = useLocale();
  const { phase, percent, noticeCode, start, cancel } = useModelImport(onChanged);
  const fileId = useId();
  const nameId = useId();
  const kindId = useId();
  const licenseId = useId();
  const [chosen, setChosen] = useState<ChosenFile | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ModelKind>(DEFAULT_KIND);
  const [licenseName, setLicenseName] = useState("");
  const [isMarkedTrained, setIsMarkedTrained] = useState(false);
  const [datasetVersion, setDatasetVersion] = useState(NO_DATASET);
  const [bundleVersions, setBundleVersions] = useState<number[]>([]);
  const [baseModelId, setBaseModelId] = useState(NO_BASE);
  const trainedId = useId();
  const datasetId = useId();
  const baseId = useId();
  const labels = strings.models.importForm;
  const isTrained = isMarkedTrained || kind === TRAINED_ONLY_KIND;

  // 바탕 모델: GGUF 어댑터만 고릅니다. 목록이 바뀌어 고른 모델이 사라졌으면 고르지 않은 것으로 봅니다.
  const bases = baseCandidates(models);
  const asksBase = needsBaseModel(kind, chosen?.modelFormat ?? null);
  const selectedBaseId = bases.some((base) => base.id === baseModelId) ? baseModelId : NO_BASE;
  const isStoredOnlyAdapter = kind === TRAINED_ONLY_KIND && !asksBase;
  const isBaseMissing = asksBase && selectedBaseId === NO_BASE;

  // 양식이 열릴 때 다 만든 묶음의 버전을 가져옵니다. 못 가져오면 "적지 않음"만 고를 수 있습니다.
  useEffect(() => {
    const abortController = new AbortController();
    const load = async (): Promise<void> => {
      const result = await requestBundleVersions(abortController.signal);
      if (result.ok && !abortController.signal.aborted) {
        setBundleVersions(result.value);
      }
    };
    void load();
    return () => abortController.abort();
  }, []);

  const isWorking = phase !== "idle";
  const isUnsupported = chosen !== null && chosen.modelFormat === null;
  const isFilled = chosen !== null && !isUnsupported && name.trim() !== "" && !isBaseMissing;
  const canStart = !isWorking && isFilled;

  /** 파일을 고르면 형식을 정하고, 이름이 비어 있으면 파일 이름으로 채웁니다. */
  const handleFile = (event: ChangeEvent<HTMLInputElement>): void => {
    const file = event.target.files?.[0];
    if (file === undefined) {
      setChosen(null);
      return;
    }
    setChosen({ file, modelFormat: formatOfFile(file.name) });
    setName((current) => (current.trim() === "" ? baseNameOfFile(file.name) : current));
  };

  /** 적은 값으로 가져오기를 시작하고, 다 올렸으면 양식을 닫습니다. */
  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canStart || chosen === null || chosen.modelFormat === null) {
      return;
    }
    const trimmedLicense = licenseName.trim();
    const wasUploaded = await start({
      name: name.trim(),
      kind,
      modelFormat: chosen.modelFormat,
      licenseName: trimmedLicense === "" ? null : trimmedLicense,
      externalTraining: isTrained,
      datasetVersion: datasetVersion === NO_DATASET ? null : datasetVersion,
      baseModelId: asksBase ? selectedBaseId : null,
      file: chosen.file,
    });
    if (wasUploaded) {
      onClose();
    }
  };

  // 진행 줄의 글: 등록하는 중이거나, 올린 양.
  let progressText: string | null = null;
  if (phase === "requesting") {
    progressText = labels.requesting;
  } else if (phase === "uploading") {
    progressText = t("models.importForm.uploading", { percent });
  }
  const barStyle: CSSProperties = { width: `${percent}%` };

  return (
    <form className={styles.form} onSubmit={(event) => void handleSubmit(event)}>
      <h3 className={styles.title}>{labels.title}</h3>

      <label className={styles.label} htmlFor={fileId}>
        {labels.file}
      </label>
      <input
        id={fileId}
        className={styles.file}
        type="file"
        accept={ACCEPTED_FILES}
        disabled={isWorking}
        onChange={handleFile}
      />
      <p className={styles.hint}>{labels.fileHint}</p>
      {isUnsupported && (
        <p className={styles.notice} role="alert">
          {labels.unsupportedFile}
        </p>
      )}

      <label className={styles.label} htmlFor={nameId}>
        {labels.name}
      </label>
      <input
        id={nameId}
        className={styles.input}
        type="text"
        autoComplete="off"
        maxLength={MAX_NAME_CHARACTERS}
        disabled={isWorking}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />

      <label className={styles.label} htmlFor={kindId}>
        {labels.kind}
      </label>
      <select
        id={kindId}
        className={styles.input}
        disabled={isWorking}
        value={kind}
        onChange={(event) => {
          const next = MODEL_KINDS.find((item) => item === event.target.value);
          setKind(next ?? DEFAULT_KIND);
        }}
      >
        {MODEL_KINDS.map((item) => (
          <option key={item} value={item}>
            {pickLabel(labels.kinds, item, item)}
          </option>
        ))}
      </select>

      {asksBase && (
        <>
          <label className={styles.label} htmlFor={baseId}>
            {labels.base}
          </label>
          <select
            id={baseId}
            className={styles.input}
            disabled={isWorking || bases.length === 0}
            value={selectedBaseId}
            onChange={(event) => setBaseModelId(event.target.value)}
          >
            <option value={NO_BASE}>{labels.baseNone}</option>
            {bases.map((base) => (
              <option key={base.id} value={base.id}>
                {base.name}
              </option>
            ))}
          </select>
          <p className={styles.hint}>{bases.length === 0 ? labels.baseEmpty : labels.baseHint}</p>
        </>
      )}
      {isStoredOnlyAdapter && <p className={styles.hint}>{labels.adapterStoredOnly}</p>}

      <label className={styles.label} htmlFor={licenseId}>
        {labels.license}
      </label>
      <input
        id={licenseId}
        className={styles.input}
        type="text"
        autoComplete="off"
        maxLength={MAX_NAME_CHARACTERS}
        disabled={isWorking}
        value={licenseName}
        onChange={(event) => setLicenseName(event.target.value)}
      />

      <label className={styles.check} htmlFor={trainedId}>
        <input
          id={trainedId}
          type="checkbox"
          disabled={isWorking || kind === TRAINED_ONLY_KIND}
          checked={isTrained}
          onChange={(event) => setIsMarkedTrained(event.target.checked)}
        />
        {labels.trained}
      </label>
      <p className={styles.hint}>{labels.trainedHint}</p>
      {isTrained && (
        <>
          <label className={styles.label} htmlFor={datasetId}>
            {labels.dataset}
          </label>
          <select
            id={datasetId}
            className={styles.input}
            disabled={isWorking}
            value={datasetVersion}
            onChange={(event) => setDatasetVersion(event.target.value)}
          >
            <option value={NO_DATASET}>{labels.datasetNone}</option>
            {bundleVersions.map((version) => {
              const label = t("models.importForm.datasetOption", { version });
              return (
                <option key={version} value={label}>
                  {label}
                </option>
              );
            })}
          </select>
        </>
      )}

      {progressText !== null && (
        <div className={styles.progress} role="status">
          <div className={styles.bar}>
            <div className={styles.barFill} style={barStyle} />
          </div>
          <span>{progressText}</span>
        </div>
      )}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.models.notices, noticeCode, strings.models.notices.fallback)}
        </p>
      )}

      <div className={styles.actions}>
        <button type="submit" className={styles.primaryButton} disabled={!canStart}>
          {labels.start}
        </button>
        {phase === "uploading" && (
          <button type="button" className={styles.button} onClick={cancel}>
            {labels.cancelUpload}
          </button>
        )}
        {!isWorking && (
          <button type="button" className={styles.button} onClick={onClose}>
            {labels.close}
          </button>
        )}
      </div>
    </form>
  );
}
