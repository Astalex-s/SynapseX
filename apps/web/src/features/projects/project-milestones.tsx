"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "./projects.module.css";

type Milestone = components["schemas"]["Milestone"];
type MilestonePage = components["schemas"]["MilestonePage"];
const dateFormat = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });

export function ProjectMilestones({ url, canEdit }: { url: string; canEdit: boolean }) {
  const [page, setPage] = useState<MilestonePage>();
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [listError, setListError] = useState("");
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [message, setMessage] = useState("");
  const creation = useRef<{ payload: string; key: string } | null>(null);

  useEffect(() => {
    const request = new AbortController();
    void json<MilestonePage>(url, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setListError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [url, revision]);

  function reload() {
    setListError("");
    setError("");
    setConflict(false);
    setLoading(true);
    setRevision((value) => value + 1);
  }

  async function more(after: string) {
    setLoading(true);
    setListError("");
    try {
      const next = await json<MilestonePage>(`${url}?after=${encodeURIComponent(after)}`);
      setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      setListError(workspaceErrorMessage(failure));
    } finally {
      setLoading(false);
    }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !title.trim()) return;
    const payload = { title: title.trim(), due_date: dueDate || null };
    const fingerprint = JSON.stringify(payload);
    // Keep the key across retries because a network failure can follow a successful write.
    if (creation.current?.payload !== fingerprint) creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await write<Milestone>(url, payload, "POST", { "Idempotency-Key": creation.current.key });
      creation.current = null;
      setCreating(false);
      setTitle("");
      setDueDate("");
      setMessage("Этап добавлен.");
      reload();
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function toggle(item: Milestone) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const saved = await write<Milestone>(`${url}/${item.id}`, { completed: !item.completed_at },
        "PATCH", { "If-Match": `"${item.version}"` });
      setPage((prior) => prior && { ...prior, items: prior.items.map((row) => row.id === saved.id ? saved : row) });
      setMessage(saved.completed_at ? "Этап завершён." : "Этап возвращён в работу.");
    } catch (failure) {
      setConflict(failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section aria-labelledby="project-milestones-title">
    <div className={styles.toolbar}>
      <h3 id="project-milestones-title">Этапы проекта</h3>
      {canEdit && <IconAction icon="add" label="Добавить этап" aria-expanded={creating}
        disabled={busy} onClick={() => setCreating((value) => !value)} />}
    </div>
    {canEdit && creating && <form className={common.editor} onSubmit={create}>
      <label>Название этапа <input required autoFocus maxLength={200} value={title} readOnly={busy}
        onChange={(event) => setTitle(event.target.value)} /></label>
      <label>Срок этапа <input type="date" value={dueDate} readOnly={busy}
        onChange={(event) => setDueDate(event.target.value)} /></label>
      <div className={common.actions}>
        <button disabled={busy || loading || conflict || !title.trim()}>Сохранить этап</button>
        <button type="button" disabled={busy} onClick={() => setCreating(false)}>Отмена</button>
      </div>
    </form>}
    {message && <p role="status">{message}</p>}
    {loading && <p role="status">Загружаем этапы…</p>}
    {error && <p role="alert">{error}</p>}
    {listError && <p role="alert">{listError}</p>}
    {(listError || conflict) && <button type="button" disabled={busy || loading} onClick={reload}>Обновить этапы</button>}
    {!loading && !listError && page?.items.length === 0 && <p>Этапов пока нет.</p>}
    {Boolean(page?.items.length) && <ul className={`${common.items} ${styles.rows}`}>
      {page?.items.map((item) => <li key={item.id}>
        <div>
          <strong>{item.title}</strong>
          <div className={styles.milestoneMeta}>
            <span>{item.completed_at ? "Завершён" : "В работе"}</span>
            {item.due_date && <time dateTime={item.due_date}>{dateFormat.format(new Date(item.due_date))}</time>}
          </div>
        </div>
        {canEdit && <IconAction icon={item.completed_at ? "reopen" : "complete"}
          label={`${item.completed_at ? "Вернуть в работу" : "Завершить этап"} «${item.title}»`}
          disabled={busy || loading || conflict || Boolean(listError)} onClick={() => void toggle(item)} />}
      </li>)}
    </ul>}
    {page?.next_cursor && !listError && <button type="button" disabled={busy || loading || conflict}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё этапы</button>}
  </section>;
}
