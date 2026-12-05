"use client";

import { useId, useRef, useState } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage } from "../../shared/workspace-api";
import styles from "./orders.module.css";

type Preview = components["schemas"]["OrderImportPreview"];
type Result = components["schemas"]["OrderImportResult"];
const mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const maxBytes = 1_000_000;

export function OrderExcel({ url, query, canEdit, onImported }: {
  url: string; query: string; canEdit: boolean; onImported: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const title = useId();
  const fileInput = useId();
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<Preview>();
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(operation: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try { await operation(); }
    catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  function download(template: boolean) {
    void run(async () => {
      const params = template ? "template=true" : query;
      const response = await fetch(`${url}/export?${params}`, { cache: "no-store" });
      if (!response.ok) {
        const problem: { detail?: string } | null = await response.json().catch(() => null);
        throw new WorkspaceApiError(response.status, response.status === 422 ? problem?.detail : undefined);
      }
      const target = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = target;
      link.download = template ? "synapsex-orders-template.xlsx" : "synapsex-orders.xlsx";
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(target), 1000);
    });
  }

  async function send<T>(path: string, snapshot: File) {
    const session = await json<components["schemas"]["SessionInfo"]>("/api/v1/session");
    return json<T>(`${url}/import${path}`, {
      method: "POST",
      headers: { "Content-Type": mime, "X-CSRF-Token": session.csrf_token },
      body: snapshot,
    });
  }

  function inspect() {
    if (!file) return;
    void run(async () => {
      if (!/\.xlsx$/i.test(file.name) || !file.size || file.size > maxBytes) {
        throw new WorkspaceApiError(422, "Выберите файл .xlsx размером до 1 МБ.");
      }
      setPreview(await send<Preview>("/preview", file));
    });
  }

  function confirm() {
    if (!file || !preview || !preview.valid_count || preview.rows.some((row) => row.errors.length)) return;
    void run(async () => {
      setResult(await send<Result>(`?fingerprint=${encodeURIComponent(preview.fingerprint)}`, file));
      setPreview(undefined);
      onImported();
    });
  }

  return <>
    <button ref={trigger} type="button" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>Excel</button>
    <dialog ref={dialog} aria-labelledby={title} onClose={() => trigger.current?.focus()}
      onCancel={(event) => { if (busy) event.preventDefault(); }}>
      <div className={styles.dialogHead}>
        <h2 id={title}>Заказы в Excel</h2>
        <IconAction icon="close" label="Закрыть Excel" disabled={busy} onClick={() => dialog.current?.close()} />
      </div>
      <div className={common.actions}>
        <button type="button" disabled={busy} onClick={() => download(false)}>Экспорт заказов</button>
        {canEdit && <button type="button" disabled={busy} onClick={() => download(true)}>Скачать шаблон</button>}
      </div>
      {canEdit && <div className={common.editor}>
        <p>Заполните шаблон и загрузите до 500 строк. Дату источника указывайте с часовым смещением ISO 8601.</p>
        <label htmlFor={fileInput}>Файл Excel</label>
        <input id={fileInput} type="file" accept={`.xlsx,${mime}`} disabled={busy} onChange={(event) => {
          setFile(event.target.files?.[0]);
          setPreview(undefined);
          setResult(undefined);
          setError("");
        }} />
        <button type="button" disabled={busy || !file} onClick={inspect}>Проверить файл</button>
      </div>}
      {busy && <p role="status">Обрабатываем файл…</p>}
      {error && <p role="alert">{error}</p>}
      {result && <p role="status">Добавлено {result.created}. Уже были импортированы {result.skipped}.</p>}
      {preview && <section aria-label="Предпросмотр импорта">
        <h3>Предпросмотр</h3>
        <p>Готово к импорту {preview.valid_count} из {preview.rows.length} строк.</p>
        <ul className={common.items}>{preview.rows.map((row) => <li key={row.row}>
          <strong>Строка {row.row}{row.title ? ` · ${row.title}` : ""}</strong>
          {row.platform && <span> · {row.platform}</span>}
          {row.errors.map((message) => <p key={message}>{message}</p>)}
        </li>)}</ul>
        <button type="button" disabled={busy || !preview.valid_count || preview.rows.some((row) => row.errors.length > 0)}
          onClick={confirm}>Импортировать заказы</button>
      </section>}
    </dialog>
  </>;
}
