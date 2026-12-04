import { useEffect, useRef, useState, type FormEvent } from "react";
import { IconAction } from "../../shared/icon-action";
import { workspaceErrorMessage } from "../../shared/workspace-api";
import type { CalendarEvent, EventDetails, EventInput } from "./calendar-events";
import { eventInstant, localDateTime } from "./event-time";
import styles from "./calendar.module.css";

type Repeat = NonNullable<EventInput["recurrence"]>["rrule"] | "";

function eventDraft(source: EventDetails | null, day: string) {
  return {
    title: source?.title ?? "",
    start: source ? localDateTime(source.starts_at) : `${day}T09:00`,
    end: source ? localDateTime(source.ends_at) : `${day}T10:00`,
  };
}

export function CalendarEventDialog({ entry, day, canEdit, onClose, onSave, onSaveOccurrence }: {
  entry: CalendarEvent | null; day: string; canEdit: boolean; onClose: () => void;
  onSave: (payload: EventInput, entry: CalendarEvent | null, key: string) => Promise<void>;
  onSaveOccurrence: (entry: CalendarEvent, replacement: EventDetails | null) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [scope, setScope] = useState<"occurrence" | "series">("occurrence");
  const [instanceDraft, setInstanceDraft] = useState(() => eventDraft(entry, day));
  const [seriesDraft, setSeriesDraft] = useState(() => eventDraft(entry?.series ?? entry, day));
  const { title, start, end } = scope === "series" ? seriesDraft : instanceDraft;
  const setDraft = scope === "series" ? setSeriesDraft : setInstanceDraft;
  const source = scope === "series" ? entry?.series : entry;
  const editOccurrence = Boolean(entry?.series && scope === "occurrence");
  const [repeat, setRepeat] = useState<Repeat>(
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
    const details = { title: title.trim(), starts_at: startsAt, ends_at: endsAt };
    if (editOccurrence && entry) {
      await persist(() => onSaveOccurrence(entry, details));
      return;
    }
    const payload: EventInput = { ...details,
      recurrence: repeat ? { rrule: repeat, time_zone: timeZone, until: until || null } : null,
    };
    const fingerprint = JSON.stringify(payload);
    // Keep retries of the same draft on the same creation key after a network failure.
    if (!entry && creation.current?.payload !== fingerprint) {
      creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    }
    await persist(() => onSave(payload, entry, creation.current?.key ?? ""));
  }

  async function persist(operation: () => Promise<void>) {
    setSaving(true);
    setError("");
    try {
      await operation();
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
      <h2 id="calendar-event-title">{entry?.series ? "Повторяющееся событие" : entry ? "Событие" : "Новое событие"}</h2>
      <IconAction icon="close" label="Закрыть событие" disabled={saving} onClick={onClose} />
    </div>
    <form className={styles.eventForm} onSubmit={submit}>
      {entry?.series && canEdit && <label>Применить изменения <select value={scope} disabled={saving} onChange={(event) => {
        setScope(event.target.value === "series" ? "series" : "occurrence");
        setError("");
      }}>
        <option value="occurrence">Только этот повтор</option>
        <option value="series">Вся серия</option>
      </select></label>}
      <label>Название <input required maxLength={200} value={title} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setDraft({ title: event.target.value, start, end })} autoFocus /></label>
      <label>Начало <input type="datetime-local" required value={start} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setDraft({ title, start: event.target.value, end })} /></label>
      <label>Окончание <input type="datetime-local" required value={end} readOnly={!canEdit}
        disabled={saving} onChange={(event) => setDraft({ title, start, end: event.target.value })} /></label>
      {!editOccurrence && (canEdit || entry?.recurrence) && <label>Повтор <select value={repeat} disabled={saving || !canEdit}
        onChange={(event) => {
          const value = event.target.value;
          if (value === "" || value === "FREQ=DAILY" || value === "FREQ=WEEKLY") setRepeat(value);
        }}>
        <option value="">Не повторять</option>
        <option value="FREQ=DAILY">Каждый день</option>
        <option value="FREQ=WEEKLY">Каждую неделю</option>
      </select></label>}
      {!editOccurrence && repeat && <>
        <label>Последний день повторов <input type="date" value={until} readOnly={!canEdit}
          disabled={saving} onChange={(event) => setUntil(event.target.value)} /></label>
        <p className={styles.eventZone}>Часовой пояс серии · {timeZone}</p>
      </>}
      {error && <p role="alert">{error}</p>}
      {canEdit && <div className={styles.controls}>
        <button disabled={saving}>
          {saving ? "Сохраняем…" : editOccurrence ? "Сохранить этот повтор" : entry?.series ? "Сохранить всю серию" : "Сохранить событие"}
        </button>
        {editOccurrence && entry && <button type="button" disabled={saving}
          onClick={() => void persist(() => onSaveOccurrence(entry, null))}>Пропустить этот повтор</button>}
      </div>}
    </form>
  </dialog>;
}
