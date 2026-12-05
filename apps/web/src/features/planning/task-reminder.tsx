"use client";

import { useEffect, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { eventInstant, localDateTime } from "./event-time";

type Reminder = components["schemas"]["ReminderTime"];

export function TaskReminder({ workspaceId, taskId }: { workspaceId: string; taskId: string }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/tasks/${encodeURIComponent(taskId)}/reminder`;
  const [stored, setStored] = useState<Reminder>();
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    const request = new AbortController();
    void json<Reminder>(url, { signal: request.signal }).then((reminder) => {
      if (request.signal.aborted) return;
      setStored(reminder);
      setDraft(reminder.scheduled_at ? localDateTime(reminder.scheduled_at) : "");
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [url, retry]);

  async function save(scheduledAt: string | null) {
    if (saving || loading) return;
    setSaving(true);
    setError("");
    setStatus("");
    try {
      const saved = await write<Reminder>(url, { scheduled_at: scheduledAt }, "PUT");
      setStored(saved);
      setDraft(saved.scheduled_at ? localDateTime(saved.scheduled_at) : "");
      setStatus(saved.scheduled_at ? "Напоминание сохранено." : "Напоминание отменено.");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setSaving(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const instant = eventInstant(draft, stored?.scheduled_at ?? undefined);
    if (!instant) {
      setError("Выберите допустимые дату и время.");
      return;
    }
    void save(instant);
  }

  if (loading) return <p role="status">Загружаем напоминание…</p>;
  if (!stored) return <div>
    <p role="alert">{error}</p>
    <button type="button" onClick={() => { setError(""); setLoading(true); setRetry(retry + 1); }}>Повторить загрузку</button>
  </div>;
  return <form className={styles.editor} onSubmit={submit}>
    <label>Дата и время напоминания
      <input type="datetime-local" value={draft} required disabled={saving} onChange={(event) => setDraft(event.target.value)} />
    </label>
    {error && <p role="alert">{error}</p>}
    {status && <p role="status">{status}</p>}
    <div className={styles.actions}>
      <button disabled={saving}>Сохранить напоминание</button>
      {stored.scheduled_at && <button type="button" disabled={saving} onClick={() => void save(null)}>Отменить напоминание</button>}
    </div>
  </form>;
}
