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
  const source = entry?.series ?? entry;
  const [start, setStart] = useState(source ? localDateTime(source.starts_at) : `${day}T09:00`);
  const [end, setEnd] = useState(source ? localDateTime(source.ends_at) : `${day}T10:00`);
  const [repeat, setRepeat] = useState<NonNullable<EventInput["recurrence"]>["rrule"] | "">(
    entry?.recurrence?.rrule ?? "",
  );
  const [until, setUntil] = useState(entry?.recurrence?.until ?? "");
  const timeZone = entry?.recurrence?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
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
    const startsAt = eventInstant(start, source?.starts_at);
    const endsAt = eventInstant(end, source?.ends_at);
    if (!title.trim() || !startsAt || !endsAt || Date.parse(endsAt) <= Date.parse(startsAt)) {
      setError("Проверьте название и местное время. Окончание должно быть позже начала.");
      return;
    }
    const payload: EventInput = { title: title.trim(), starts_at: startsAt, ends_at: endsAt,
      recurrence: repeat ? { rrule: repeat, time_zone: timeZone, until: until || null } : null,
    };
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
      <h2 id="calendar-event-title">{entry?.series ? "Серия событий" : entry ? "Событие" : "Новое событие"}</h2>
      <IconAction icon="close" label="Закрыть событие" disabled={saving} onClick={onClose} />
    </div>
    <form className={styles.eventForm} onSubmit={submit}>
      <label>Название <input required maxLength={200} value={title} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setTitle(event.target.value)} autoFocus /></label>
      <label>Начало <input type="datetime-local" required value={start} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setStart(event.target.value)} /></label>
      <label>Окончание <input type="datetime-local" required value={end} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setEnd(event.target.value)} /></label>
      {(canEdit || entry?.recurrence) && <label>Повтор <select value={repeat} disabled={saving || !canEdit}
        onChange={(event) => {
          const value = event.target.value;
          if (value === "" || value === "FREQ=DAILY" || value === "FREQ=WEEKLY") setRepeat(value);
        }}>
        <option value="">Не повторять</option>
        <option value="FREQ=DAILY">Каждый день</option>
        <option value="FREQ=WEEKLY">Каждую неделю</option>
      </select></label>}
      {repeat && <>
        <label>Последний день повторов <input type="date" value={until} readOnly={!canEdit}
          disabled={saving} onChange={(event) => setUntil(event.target.value)} /></label>
        <p className={styles.eventZone}>Часовой пояс серии · {timeZone}</p>
      </>}
      {error && <p role="alert">{error}</p>}
      {canEdit && <button className={styles.saveEvent} disabled={saving}>
        {saving ? "Сохраняем…" : entry?.series ? "Сохранить всю серию" : "Сохранить событие"}
      </button>}
    </form>
  </dialog>;
}
