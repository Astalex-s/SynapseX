"use client";

import { useRef, useState } from "react";
import { IconAction } from "../../shared/icon-action";
import { localDay } from "../../shared/local-day";
import { calendarPeriod, formatCalendarPeriod, moveCalendar, type CalendarSelection, type CalendarView } from "./calendar-dates";
import { CalendarEventDialog } from "./calendar-event-dialog";
import { useCalendarEvents, type CalendarEvent } from "./calendar-events";
import { TaskList } from "./today";
import styles from "./calendar.module.css";

const viewLabels = { day: "День", week: "Неделя", month: "Месяц" } as const;
const views = ["day", "week", "month"] as const;

type CalendarProps = {
  workspaceId: string; canEdit: boolean; detailsWidth: number;
  onResize: (width: number, commit: boolean) => void;
};

export function Calendar(props: CalendarProps) {
  const [anchor, setAnchor] = useState(localDay);
  const [view, setView] = useState<CalendarView>("week");
  const period = calendarPeriod(anchor, view);
  const calendar = { ...period, anchor, view, today: localDay() };

  return <div className={styles.calendar}>
    <div className={styles.toolbar}>
      <div className={styles.controls}>
        <IconAction icon="previous" label="Предыдущий период" onClick={() => setAnchor(moveCalendar(anchor, view, -1))} />
        <IconAction icon="next" label="Следующий период" onClick={() => setAnchor(moveCalendar(anchor, view, 1))} />
        <button type="button" className={styles.mode} onClick={() => setAnchor(localDay())}>Сегодня</button>
      </div>
      <h2 className={styles.period} aria-live="polite">{formatCalendarPeriod(anchor, view, period.days)}</h2>
      <div className={styles.controls} role="group" aria-label="Вид календаря">
        {views.map((value) => <button key={value} type="button" className={styles.mode}
          aria-pressed={view === value} onClick={() => setView(value)}>{viewLabels[value]}</button>)}
      </div>
    </div>
    <CalendarContent key={`${props.workspaceId}:${view}:${period.start}`} {...props} calendar={calendar} />
  </div>;
}

function CalendarContent({ workspaceId, canEdit, detailsWidth, onResize, calendar }: CalendarProps & {
  calendar: CalendarSelection;
}) {
  const events = useCalendarEvents(workspaceId, calendar.start, calendar.end);
  const [dialog, setDialog] = useState<{ entry: CalendarEvent | null } | null>(null);
  const eventTrigger = useRef<HTMLButtonElement | null>(null);
  const listSection = useRef<HTMLDivElement | null>(null);

  function open(entry: CalendarEvent | null, trigger: HTMLButtonElement) {
    eventTrigger.current = trigger;
    setDialog({ entry });
  }

  function close() {
    setDialog(null);
    // A changed event may no longer be visible in the selected period.
    requestAnimationFrame(() => {
      const target = eventTrigger.current?.isConnected ? eventTrigger.current : listSection.current;
      target?.focus();
    });
  }

  const eventActions = <>
    {canEdit && <IconAction icon="add" label="Новое событие" onClick={(event) => open(null, event.currentTarget)} />}
    {events.loading && <p role="status">Загружаем события…</p>}
    {events.status && <p role="status">{events.status}</p>}
    {events.error && <div>
      <p role="alert">{events.error}</p>
      <button type="button" disabled={events.busy || events.loading} onClick={events.reload}>Обновить события</button>
    </div>}
    {events.after && <button type="button" disabled={events.busy || events.loading} onClick={() => void events.more()}>
      Ещё события
    </button>}
  </>;

  return <div ref={listSection} className={styles.calendarContent} tabIndex={-1}>
    <TaskList workspaceId={workspaceId} canEdit={canEdit} view="calendar" calendar={calendar}
      calendarFeedback={eventActions}
      calendarEvents={{ entries: events.events, busy: events.loading || events.busy, open,
        empty: !events.loading && !events.error && events.events.length === 0,
        move: (entry, day) => void events.move(entry, day) }}
      detailsWidth={detailsWidth} onResize={onResize} />
    {dialog && <CalendarEventDialog entry={dialog.entry} workspaceId={workspaceId} day={calendar.anchor} canEdit={canEdit}
      onClose={close} onSave={events.save} onSaveOccurrence={events.saveOccurrence} onSaveFuture={events.saveFuture} />}
  </div>;
}
