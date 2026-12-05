import { useEffect, useRef, useState, type FormEvent } from "react";
import { IconAction } from "../../shared/icon-action";
import { workspaceErrorMessage } from "../../shared/workspace-api";
import type { CalendarEvent, EventDetails, EventInput } from "./calendar-events";
import { eventInstant, localDateTime } from "./event-time";
import { ReminderEditor } from "./task-reminder";
import styles from "./calendar.module.css";

type Repeat = NonNullable<EventInput["recurrence"]>["rrule"] | "";
type EditScope = "occurrence" | "future" | "series";

function eventDraft(source: EventDetails | null, day: string) {
  return {
    title: source?.title ?? "",
    start: source ? localDateTime(source.starts_at) : `${day}T09:00`,
    end: source ? localDateTime(source.ends_at) : `${day}T10:00`,
  };
}

export function CalendarEventDialog({ entry, workspaceId, day, canEdit, onClose, onSave, onSaveOccurrence, onSaveFuture }: {
  entry: CalendarEvent | null; workspaceId: string; day: string; canEdit: boolean; onClose: () => void;
  onSave: (payload: EventInput, entry: CalendarEvent | null, key: string) => Promise<void>;
  onSaveOccurrence: (entry: CalendarEvent, replacement: EventDetails | null) => Promise<void>;
  onSaveFuture: (entry: CalendarEvent, replacement: EventInput) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [scope, setScope] = useState<EditScope>("occurrence");
  const series = entry?.series;
  // A moved occurrence retains its own draft. A split starts from its original slot.
  const nominal = series ? {
    title: series.title,
    starts_at: series.original_starts_at,
    ends_at: new Date(Date.parse(series.original_starts_at) + Date.parse(series.ends_at) - Date.parse(series.starts_at)).toISOString(),
  } : null;
  const sources = { occurrence: entry, future: nominal, series: series ?? entry };
  const [drafts, setDrafts] = useState(() => ({
    occurrence: eventDraft(sources.occurrence, day),
    future: eventDraft(sources.future, day),
    series: eventDraft(sources.series, day),
  }));
  const { title, start, end } = drafts[scope];
  const setDraft = (draft: ReturnType<typeof eventDraft>) => setDrafts({ ...drafts, [scope]: draft });
  const source = sources[scope];
  const editOccurrence = Boolean(entry?.series && scope === "occurrence");
  const initialRule: { repeat: Repeat; until: string } = {
    repeat: entry?.recurrence?.rrule ?? "", until: entry?.recurrence?.until ?? "",
  };
  const [rules, setRules] = useState({
    occurrence: initialRule, future: initialRule, series: initialRule,
  });
  const { repeat, until } = rules[scope];
  const timeZone = entry?.recurrence?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  const [saving, setSaving] = useState(false);
  const [reminderOpen, setReminderOpen] = useState(false);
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
    if (scope === "future" && entry) {
      await persist(() => onSaveFuture(entry, payload));
      return;
    }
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
        const value = event.target.value;
        if (value === "occurrence" || value === "future" || value === "series") setScope(value);
        setError("");
      }}>
        <option value="occurrence">Только этот повтор</option>
        <option value="future">Этот и следующие повторы</option>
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
          if (value === "" || value === "FREQ=DAILY" || value === "FREQ=WEEKLY") {
            setRules({ ...rules, [scope]: { repeat: value, until } });
          }
        }}>
        <option value="">Не повторять</option>
        <option value="FREQ=DAILY">Каждый день</option>
        <option value="FREQ=WEEKLY">Каждую неделю</option>
      </select></label>}
      {!editOccurrence && repeat && <>
        <label>Последний день повторов <input type="date" value={until} readOnly={!canEdit}
          disabled={saving} onChange={(event) => setRules({ ...rules, [scope]: { repeat, until: event.target.value } })} /></label>
        <p className={styles.eventZone}>Часовой пояс серии · {timeZone}</p>
      </>}
      {error && <p role="alert">{error}</p>}
      {canEdit && <div className={styles.controls}>
        <button disabled={saving}>
          {saving ? "Сохраняем…" : editOccurrence ? "Сохранить этот повтор" :
            scope === "future" ? "Сохранить этот и следующие" : entry?.series ? "Сохранить всю серию" : "Сохранить событие"}
        </button>
        {editOccurrence && entry && <button type="button" disabled={saving}
          onClick={() => void persist(() => onSaveOccurrence(entry, null))}>Пропустить этот повтор</button>}
      </div>}
    </form>
    {entry && canEdit && <div className={styles.eventReminder}>
      <IconAction icon="bell" label="Напоминание о событии"
        aria-expanded={reminderOpen} disabled={saving}
        onClick={() => setReminderOpen(!reminderOpen)} />
      {reminderOpen && <ReminderEditor kind="event" url={
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/calendar/events/${encodeURIComponent(entry.series?.id ?? entry.id)}/reminder` +
        (entry.series ? `?original_starts_at=${encodeURIComponent(entry.series.original_starts_at)}` : "")
      } />}
    </div>}
  </dialog>;
}
