import { useEffect, useRef, useState, type FormEvent } from "react";
import { IconAction } from "../../shared/icon-action";
import { workspaceErrorMessage } from "../../shared/workspace-api";
import type { CalendarEvent, EventInput } from "./calendar-events";
import { eventInstant, localDateTime } from "./event-time";
import styles from "./calendar.module.css";

export function CalendarEventDialog({ entry, day, canEdit, onClose, onSave }: {
  entry: CalendarEvent | null; day: string; canEdit: boolean; onClose: () => void;
  onSave: (payload: EventInput, entry: CalendarEvent | null, key: string) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [title, setTitle] = useState(entry?.title ?? "");
  const [start, setStart] = useState(entry ? localDateTime(entry.starts_at) : `${day}T09:00`);
  const [end, setEnd] = useState(entry ? localDateTime(entry.ends_at) : `${day}T10:00`);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const creation = useRef<{ payload: string; key: string } | null>(null);

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canEdit || saving) return;
    const startsAt = eventInstant(start, entry?.starts_at);
    const endsAt = eventInstant(end, entry?.ends_at);
    if (!title.trim() || !startsAt || !endsAt || Date.parse(endsAt) <= Date.parse(startsAt)) {
      setError("Проверьте название и местное время. Окончание должно быть позже начала.");
      return;
    }
    const payload = { title: title.trim(), starts_at: startsAt, ends_at: endsAt };
    const fingerprint = JSON.stringify(payload);
    // Keep retries of the same draft on the same creation key after a network failure.
    if (!entry && creation.current?.payload !== fingerprint) {
      creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    }
    setSaving(true);
    setError("");
    try {
      await onSave(payload, entry, creation.current?.key ?? "");
      onClose();
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
      setSaving(false);
    }
  }

  return <dialog ref={dialog} aria-labelledby="calendar-event-title" onCancel={(event) => {
    event.preventDefault();
    if (!saving) onClose();
  }}>
    <div className={styles.dialogHeader}>
      <h2 id="calendar-event-title">{entry ? "Событие" : "Новое событие"}</h2>
      <IconAction icon="close" label="Закрыть событие" disabled={saving} onClick={onClose} />
    </div>
    <form className={styles.eventForm} onSubmit={submit}>
      <label>Название <input required maxLength={200} value={title} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setTitle(event.target.value)} autoFocus /></label>
      <label>Начало <input type="datetime-local" required value={start} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setStart(event.target.value)} /></label>
      <label>Окончание <input type="datetime-local" required value={end} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setEnd(event.target.value)} /></label>
      {error && <p role="alert">{error}</p>}
      {canEdit && <button className={styles.saveEvent} disabled={saving}>{saving ? "Сохраняем…" : "Сохранить событие"}</button>}
    </form>
  </dialog>;
}
