"use client";

import { useState } from "react";
import { IconAction } from "../../shared/icon-action";
import { calendarPeriod, formatCalendarPeriod, localDay, moveCalendar, type CalendarView } from "./calendar-dates";
import { TaskList } from "./today";
import styles from "./calendar.module.css";

const viewLabels = { day: "День", week: "Неделя", month: "Месяц" } as const;
const views = ["day", "week", "month"] as const;

export function Calendar({ workspaceId, canEdit, detailsWidth, onResize }: {
  workspaceId: string; canEdit: boolean; detailsWidth: number;
  onResize: (width: number, commit: boolean) => void;
}) {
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
    <TaskList key={`${view}:${period.start}`} workspaceId={workspaceId} canEdit={canEdit}
      view="calendar" calendar={calendar} detailsWidth={detailsWidth} onResize={onResize} />
  </div>;
}
