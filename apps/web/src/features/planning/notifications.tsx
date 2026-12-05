"use client";

import { useEffect, useRef, useState } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import { json, workspaceErrorMessage } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";

type Page = components["schemas"]["NotificationPage"];
const formatTime = new Intl.DateTimeFormat("ru", { dateStyle: "medium", timeStyle: "short" });

export function Notifications({ workspaceId }: { workspaceId: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const request = useRef<AbortController | null>(null);
  const [page, setPage] = useState<Page>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/notifications`;

  useEffect(() => () => request.current?.abort(), []);

  async function load(after?: string) {
    request.current?.abort();
    const pending = new AbortController();
    request.current = pending;
    setLoading(true);
    setError("");
    try {
      const next = await json<Page>(after ? `${url}?after=${encodeURIComponent(after)}` : url, { signal: pending.signal });
      if (pending.signal.aborted) return;
      setPage((current) => ({
        ...next,
        items: after && current ? [...new Map([...current.items, ...next.items].map((item) => [item.id, item])).values()] : next.items,
      }));
    } catch (failure) {
      if (!pending.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!pending.signal.aborted) setLoading(false);
    }
  }

  return <>
    <IconAction icon="bell" label="Уведомления" aria-haspopup="dialog" onClick={(event) => {
      trigger.current = event.currentTarget;
      dialog.current?.showModal();
      void load();
    }} />
    <dialog ref={dialog} aria-labelledby="workspace-notifications" onClose={() => {
      request.current?.abort();
      trigger.current?.focus();
    }}>
      <h2 id="workspace-notifications">Уведомления</h2>
      {loading && <p role="status">Загружаем уведомления…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && !error && !page?.items.length && <p>Пока нет уведомлений.</p>}
      {page?.items.length ? <ul className={styles.items}>
        {page.items.map((item) => <li key={item.id}>
          <strong>{item.title}</strong>
          <p>{item.event_id ? "Напоминание о событии" : "Напоминание о задаче"} · <time dateTime={item.scheduled_at}>{formatTime.format(new Date(item.scheduled_at))}</time></p>
        </li>)}
      </ul> : null}
      <div className={styles.actions}>
        <button type="button" disabled={loading} onClick={() => void load()}>Обновить</button>
        {page?.next_cursor && <button type="button" disabled={loading}
          onClick={() => void load(page.next_cursor ?? undefined)}>Показать ещё</button>}
        <button type="button" onClick={() => dialog.current?.close()}>Закрыть</button>
      </div>
    </dialog>
  </>;
}
