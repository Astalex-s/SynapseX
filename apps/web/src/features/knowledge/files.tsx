"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import styles from "./notes.module.css";

type FilePage = components["schemas"]["FilePage"];
type StoredFile = components["schemas"]["QuarantinedFile"];
const MAX_FILE_BYTES = 25 * 1024 * 1024;
const states = { quarantined: "В карантине", clean: "Проверен", rejected: "Отклонён" } as const;
const MAX_TEXT_PREVIEW = 128 * 1024;

export function WorkspaceFiles({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/files`;
  const [page, setPage] = useState<FilePage>();
  const [file, setFile] = useState<File>();
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<{ id: string; text: string }>();
  const [trash, setTrash] = useState(false);
  const attempt = useRef<{ file: File; key: string } | null>(null);
  const listing = trash ? `${url}?trash=true` : url;

  useEffect(() => {
    const request = new AbortController();
    void json<FilePage>(listing, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [listing, revision]);

  async function more(after: string) {
    setLoading(true);
    setError("");
    try {
      const separator = trash ? "&" : "?";
      const next = await json<FilePage>(`${listing}${separator}after=${encodeURIComponent(after)}`);
      setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setLoading(false); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || busy) return;
    if (file.size === 0 || file.size > MAX_FILE_BYTES) {
      setError("Выберите непустой файл размером до 25 МБ.");
      return;
    }
    if (attempt.current?.file !== file) attempt.current = { file, key: crypto.randomUUID() };
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const session = await json<components["schemas"]["SessionInfo"]>("/api/v1/session");
      await json<components["schemas"]["QuarantinedFile"]>(url, {
        method: "POST", body: file, headers: { "Content-Type": "application/octet-stream",
          "X-File-Name": encodeURIComponent(file.name),
          "X-CSRF-Token": session.csrf_token, "Idempotency-Key": attempt.current.key },
      });
      form.reset();
      setFile(undefined);
      setMessage("Файл помещён в карантин.");
      refresh();
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  function refresh() {
    setError("");
    setLoading(true);
    setRevision((value) => value + 1);
  }

  async function scan(item: StoredFile) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const current = await write<StoredFile>(`${url}/${encodeURIComponent(item.id)}/scan`, undefined, "POST");
      setPage((prior) => prior && { ...prior, items: prior.items.map((row) => row.id === current.id ? current : row) });
      setMessage(current.state === "clean" ? "Проверка пройдена." : "Файл отклонён сканером.");
    } catch (failure) {
      setError(failure instanceof WorkspaceApiError && failure.status === 503
        ? "Сканер недоступен. Файл остаётся в карантине." : workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  async function openPreview(item: StoredFile) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${url}/${encodeURIComponent(item.id)}/content`, { cache: "no-store" });
      if (!response.ok) throw new WorkspaceApiError(response.status);
      setPreview({ id: item.id, text: await response.text() });
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function lifecycle(item: StoredFile, action: "trash" | "restore" | "purge") {
    if (busy) return;
    if (action === "purge" && !window.confirm(`Удалить «${item.name}» окончательно?`)) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await write<StoredFile | null>(`${url}/${encodeURIComponent(item.id)}/lifecycle`, { action }, "PUT");
      setPreview(undefined);
      setPage((prior) => prior && { ...prior, items: prior.items.filter((entry) => entry.id !== item.id) });
      setMessage({ trash: "Файл в корзине.", restore: "Файл восстановлен.", purge: "Файл удалён." }[action]);
      refresh();
    } catch (failure) {
      setError(failure instanceof WorkspaceApiError && failure.status === 409
        ? action === "purge" ? "Файл ещё хранится или связан с записью." : "Сначала снимите связи файла с записями."
        : workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  return <section aria-label="Файлы">
    <button type="button" aria-pressed={trash} disabled={busy || loading} onClick={() => {
      setTrash(!trash);
      setPage(undefined);
      setMessage("");
      setPreview(undefined);
      refresh();
    }}>Корзина файлов</button>
    {canEdit && !trash && <form className={common.editor} onSubmit={upload}>
      <label>Файл <input type="file" accept=".pdf,.docx,.txt,.md,.png,.jpg,.jpeg,.webp" disabled={busy}
        onChange={(event) => setFile(event.target.files?.[0])} /></label>
      <button disabled={!file || busy || loading}>Загрузить в карантин</button>
    </form>}
    {message && <p role="status">{message}</p>}
    {loading && <p role="status">Загружаем список файлов…</p>}
    {error && <><p role="alert">{error}</p><button disabled={busy || loading} type="button" onClick={refresh}>Обновить список</button></>}
    {!loading && !error && page?.items.length === 0 && <p>{trash ? "Корзина пуста." : "Файлов пока нет."}</p>}
    {trash && page && <p>{page.retention_days ? `Срок хранения в корзине: ${page.retention_days} дн.`
      : "Для окончательного удаления нужно настроить срок хранения."}</p>}
    <ul className={common.items}>{page?.items.map((item) => <li key={item.id}>
      <strong className={styles.preview}>{item.name}</strong>
      <span className={styles.metadata}>{item.size.toLocaleString("ru")} Б · {states[item.state ?? "quarantined"]}</span>
      <div className={common.actions}>
        {canEdit && !trash && <IconAction icon="archive" label={`В корзину «${item.name}»`}
          disabled={busy || loading} onClick={() => void lifecycle(item, "trash")} />}
        {canEdit && trash && <IconAction icon="restore" label={`Восстановить «${item.name}»`}
          disabled={busy || loading} onClick={() => void lifecycle(item, "restore")} />}
        {canEdit && trash && page?.purge_before && item.trashed_at &&
          Date.parse(item.trashed_at) <= Date.parse(page.purge_before) &&
          <IconAction icon="close" label={`Удалить окончательно «${item.name}»`}
            disabled={busy || loading} onClick={() => void lifecycle(item, "purge")} />}
        {canEdit && !trash && (!item.state || item.state === "quarantined") && <IconAction icon="inspect"
          label={`Проверить «${item.name}»`} disabled={busy || loading} onClick={() => void scan(item)} />}
        {!trash && item.state === "clean" && <>
          <a href={`${url}/${encodeURIComponent(item.id)}/content`} download={item.name}>Скачать</a>
          {item.size <= MAX_TEXT_PREVIEW && ["text/plain", "text/markdown"].includes(item.media_type) &&
            <button type="button" disabled={busy} aria-expanded={preview?.id === item.id}
              onClick={() => preview?.id === item.id ? setPreview(undefined) : void openPreview(item)}>
              {preview?.id === item.id ? "Скрыть предпросмотр" : "Предпросмотр"}
            </button>}
        </>}
      </div>
      {preview?.id === item.id && <p className={styles.preview}>{preview.text}</p>}
    </li>)}</ul>
    {page?.next_cursor && !error && <button type="button" disabled={busy || loading}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё файлы</button>}
  </section>;
}
