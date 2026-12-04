import { useRef, useState } from "react";
import type { components } from "@synapsex/api-client";
import { formatCalendarDay, type CalendarSelection } from "./calendar-dates";
import styles from "./calendar.module.css";

type Task = components["schemas"]["Task"];
const dueDateDrag = "application/synapsex-task-due-date";

export function CalendarGrid({ calendar, tasks, detailId, canMove, onOpen, onMove }: {
  calendar: CalendarSelection; tasks: Task[]; detailId: string | null; canMove: boolean;
  onOpen: (task: Task, trigger: HTMLButtonElement) => void;
  onMove: (task: Task, day: string) => void;
}) {
  const draggedTask = useRef<Task | null>(null);
  const [dropDay, setDropDay] = useState<string | null>(null);
  const { days, anchor, today, view } = calendar;

  return <div className={styles.calendarViewport}>
    <ol className={styles.days} data-view={view} aria-label="Дни календаря">
      {days.map((day) => {
        const entries = tasks.filter((task) => task.start_date === day || task.due_date === day);
        return <li key={day} className={styles.day} data-empty={entries.length === 0}
          data-outside={view === "month" && day.slice(0, 7) !== anchor.slice(0, 7)}
          data-drop={dropDay === day}
          onDragOver={canMove ? (event) => {
            if (!draggedTask.current || !event.dataTransfer.types.includes(dueDateDrag)) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = "move";
            setDropDay(day);
          } : undefined}
          onDragLeave={(event) => {
            if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDropDay(null);
          }}
          onDrop={canMove ? (event) => {
            const task = draggedTask.current;
            if (!task || event.dataTransfer.getData(dueDateDrag) !== task.id) return;
            event.preventDefault();
            draggedTask.current = null;
            setDropDay(null);
            if (task.due_date !== day) onMove(task, day);
          } : undefined}>
          <h3 className={styles.dayHeading}><time dateTime={day} aria-current={day === today ? "date" : undefined}>
            {formatCalendarDay(day)}
          </time></h3>
          {entries.length > 0 && <ul className={styles.entries}>
            {entries.map((task) => {
              const isDue = task.due_date === day;
              const isStart = task.start_date === day;
              const draggable = canMove && isDue;
              return <li key={task.id}>
                <button type="button" className={styles.entry} draggable={draggable}
                  data-completed={task.status === "completed"} data-due={isDue}
                  aria-expanded={task.id === detailId} aria-controls={task.id === detailId ? "task-inspector" : undefined}
                  onClick={(event) => onOpen(task, event.currentTarget)}
                  onDragStart={draggable ? (event) => {
                    // Keep the task scoped to this grid and put only its identifier in the drag payload.
                    draggedTask.current = task;
                    event.dataTransfer.setData(dueDateDrag, task.id);
                    event.dataTransfer.effectAllowed = "move";
                  } : undefined}
                  onDragEnd={() => {
                    draggedTask.current = null;
                    setDropDay(null);
                  }}>
                  <span>{task.title}</span>
                  <small>{isDue && isStart ? "Начало и срок" : isDue ? "Срок" : "Начало"}</small>
                </button>
              </li>;
            })}
          </ul>}
        </li>;
      })}
    </ol>
  </div>;
}
