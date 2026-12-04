import { useRef, useState } from "react";
import type { components } from "@synapsex/api-client";
import { formatCalendarDay, type CalendarSelection } from "./calendar-dates";
import type { CalendarEvent } from "./calendar-events";
import { eventTimeLabel, localDateTime, localMidnight } from "./event-time";
import styles from "./calendar.module.css";

type Task = components["schemas"]["Task"];
const calendarEntryDrag = "application/synapsex-calendar-entry";
type CalendarEntry =
  | { kind: "task"; task: Task; due: boolean; starts: boolean }
  | { kind: "event"; event: CalendarEvent; starts: boolean };

export type CalendarEventGrid = {
  entries: CalendarEvent[];
  busy: boolean;
  empty: boolean;
  open: (event: CalendarEvent, trigger: HTMLButtonElement) => void;
  move: (event: CalendarEvent, day: string) => void;
};

export function CalendarGrid({ calendar, tasks, detailId, canMove, onOpen, onMove, events }: {
  calendar: CalendarSelection; tasks: Task[]; detailId: string | null; canMove: boolean;
  onOpen: (task: Task, trigger: HTMLButtonElement) => void;
  onMove: (task: Task, day: string) => void;
  events: CalendarEventGrid;
}) {
  const dragged = useRef<CalendarEntry | null>(null);
  const [dropDay, setDropDay] = useState<string | null>(null);
  const { days, anchor, today, view } = calendar;

  return <div className={styles.calendarViewport}>
    <ol className={styles.days} data-view={view} aria-label="Дни календаря">
      {days.map((day, index) => {
        const dayStart = localMidnight(day);
        const dayEnd = localMidnight(days[index + 1] ?? calendar.end);
        const entries: CalendarEntry[] = [
          ...events.entries.filter((event) =>
            dayStart !== dayEnd && Date.parse(event.starts_at) < Date.parse(dayEnd) && Date.parse(event.ends_at) > Date.parse(dayStart),
          ).sort((left, right) => Date.parse(left.starts_at) - Date.parse(right.starts_at))
            .map((event) => ({ kind: "event" as const, event, starts: Date.parse(event.starts_at) >= Date.parse(dayStart) })),
          ...tasks.filter((task) => task.start_date === day || task.due_date === day)
            .map((task) => ({ kind: "task" as const, task, due: task.due_date === day, starts: task.start_date === day })),
        ];
        return <li key={day} className={styles.day} data-empty={entries.length === 0}
          data-outside={view === "month" && day.slice(0, 7) !== anchor.slice(0, 7)}
          data-drop={dropDay === day}
          onDragOver={canMove ? (event) => {
            if (!dragged.current || !event.dataTransfer.types.includes(calendarEntryDrag)) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = "move";
            setDropDay(day);
          } : undefined}
          onDragLeave={(event) => {
            if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDropDay(null);
          }}
          onDrop={canMove ? (event) => {
            const entry = dragged.current;
            if (!entry || event.dataTransfer.getData(calendarEntryDrag) !== (entry.kind === "task" ? entry.task.id : entry.event.id)) return;
            event.preventDefault();
            dragged.current = null;
            setDropDay(null);
            if (entry.kind === "task" && entry.task.due_date !== day) onMove(entry.task, day);
            if (entry.kind === "event" && !events.busy && !localDateTime(entry.event.starts_at).startsWith(day)) {
              events.move(entry.event, day);
            }
          } : undefined}>
          <h3 className={styles.dayHeading}><time dateTime={day} aria-current={day === today ? "date" : undefined}>
            {formatCalendarDay(day)}
          </time></h3>
          {entries.length > 0 && <ul className={styles.entries}>
            {entries.map((entry) => {
              const isTask = entry.kind === "task";
              const item = isTask ? entry.task : entry.event;
              const draggable = canMove && (isTask ? entry.due : entry.starts && !entry.event.series && !events.busy);
              return <li key={`${entry.kind}:${item.id}`}>
                <button type="button" className={styles.entry} draggable={draggable}
                  data-completed={isTask && entry.task.status === "completed"} data-due={isTask && entry.due}
                  data-kind={entry.kind} aria-haspopup={isTask ? undefined : "dialog"}
                  aria-expanded={isTask ? item.id === detailId : undefined}
                  aria-controls={isTask && item.id === detailId ? "task-inspector" : undefined}
                  onClick={(event) => {
                    if (entry.kind === "task") onOpen(entry.task, event.currentTarget);
                    else events.open(entry.event, event.currentTarget);
                  }}
                  onDragStart={draggable ? (event) => {
                    // Keep the entry scoped to this grid and put only its identifier in the drag payload.
                    dragged.current = entry;
                    event.dataTransfer.setData(calendarEntryDrag, item.id);
                    event.dataTransfer.effectAllowed = "move";
                  } : undefined}
                  onDragEnd={() => {
                    dragged.current = null;
                    setDropDay(null);
                  }}>
                  <span>{item.title}</span>
                  <small>{entry.kind === "task"
                    ? entry.due && entry.starts ? "Начало и срок" : entry.due ? "Срок" : "Начало"
                    : `${eventTimeLabel(entry.event.starts_at, entry.event.ends_at, dayStart, dayEnd)}${entry.event.series ? " · Повтор" : ""}`}</small>
                </button>
              </li>;
            })}
          </ul>}
        </li>;
      })}
    </ol>
  </div>;
}
