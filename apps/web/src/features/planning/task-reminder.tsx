"use client";

import { useEffect, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { eventInstant, localDateTime } from "./event-time";

type Reminder = components["schemas"]["ReminderTime"] | components["schemas"]["EventReminder"];

export function ReminderEditor({ url, kind }: { url: string; kind: "task" | "event" }) {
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
      setDraft(reminderDraft(reminder));
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [url, retry]);

  async function save(value: string | null) {
    if (saving || loading) return;
    setSaving(true);
    setError("");
    setStatus("");
    try {
      const body = kind === "task" ? { scheduled_at: value } : { minutes_before: value === null ? null : Number(value) };
      const saved = await write<Reminder>(url, body, "PUT");
      setStored(saved);
      setDraft(reminderDraft(saved));
      setStatus(value !== null ? "Напоминание сохранено." : "Напоминание отменено.");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setSaving(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (kind === "event") {
      void save(draft);
      return;
    }
    const instant = eventInstant(draft, stored && "scheduled_at" in stored ? stored.scheduled_at ?? undefined : undefined);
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
    <label>{kind === "event" ? "За сколько минут до начала" : "Дата и время напоминания"}
      <input type={kind === "event" ? "number" : "datetime-local"}
        min={kind === "event" ? 0 : undefined} max={kind === "event" ? 10080 : undefined}
        value={draft} required disabled={saving} onChange={(event) => setDraft(event.target.value)} />
    </label>
    {error && <p role="alert">{error}</p>}
    {status && <p role="status">{status}</p>}
    <div className={styles.actions}>
      <button disabled={saving}>Сохранить напоминание</button>
      {reminderDraft(stored) !== "" && <button type="button" disabled={saving} onClick={() => void save(null)}>Отменить напоминание</button>}
    </div>
  </form>;
}

function reminderDraft(reminder: Reminder) {
  if ("scheduled_at" in reminder) return reminder.scheduled_at ? localDateTime(reminder.scheduled_at) : "";
  return reminder.minutes_before?.toString() ?? "";
}
