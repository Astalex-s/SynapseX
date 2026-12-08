"use client";

import type { components } from "@synapsex/api-client";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type FormEvent, type ReactNode } from "react";
import { workspaceErrorMessage, json, write } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { priorities, TaskEditor } from "./task-editor";
import { PaneDivider } from "../../shared/pane-divider";
import { IconAction } from "../../shared/icon-action";
import { CalendarGrid, type CalendarEventGrid } from "./calendar-grid";
import { ReminderEditor } from "./task-reminder";
import { localDay } from "../../shared/local-day";
import type { CalendarSelection } from "./calendar-dates";

type Task = components["schemas"]["Task"];
type TaskPage = components["schemas"]["TaskPage"];
type TaskChange = components["schemas"]["TaskChange"];
type TaskBatch = components["schemas"]["TaskBatch"];
type TaskBatchResult = components["schemas"]["TaskBatchResult"];
type TaskAction = TaskBatch["action"];
type Sort = NonNullable<import("@synapsex/api-client").operations["list_tasks"]["parameters"]["query"]>["sort"];
type Priority = Task["priority"];
const groups = ["Просрочено", "На сегодня", "Без срока"] as const;

function groupTask(task: Task, day: string) {
  if (task.due_date && task.due_date < day) return groups[0];
  if (task.start_date || task.due_date) return groups[1];
  return groups[2];
}

function upcomingDate(task: Task, day: string) {
  const start = task.start_date && task.start_date > day ? task.start_date : null;
  const due = task.due_date && task.due_date > day ? task.due_date : null;
  return start && due ? (start < due ? start : due) : start ?? due;
}

const upcomingHeading = new Intl.DateTimeFormat("ru", {
  dateStyle: "long", timeZone: "UTC",
});

function TaskDetails({ task, change, disabled, onSaved }: {
  task: Task; change: ((changes: TaskChange) => void) | null; disabled: boolean; onSaved: (task: Task) => void;
}) {
  const [date, setDate] = useState(task.due_date ?? "");
  const [scheduling, setScheduling] = useState(false);
  const [editing, setEditing] = useState(false);
  const [reminderOpen, setReminderOpen] = useState(false);

  function schedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    change?.({ status: task.status, due_date: date || null });
  }

  return <div className={styles.taskDetails}>
    <h3>{task.title}</h3>
    {task.status === "completed" && <p>Выполнена</p>}
    {task.description && task.description !== task.source_text && <p>{task.description}</p>}
    <p>{priorities[task.priority]} приоритет{task.estimate_seconds != null && ` · ${task.estimate_seconds / 60} мин.`}</p>
    {task.due_date && <time dateTime={task.due_date}>{task.due_date}</time>}
    {task.start_date && <p>Начало: <time dateTime={task.start_date}>{task.start_date}</time></p>}
    {task.parent_title && <p>Родительская задача: {task.parent_title}</p>}
    {task.tags.length > 0 && <p>Теги: {task.tags.join(", ")}</p>}
    {task.source_inbox_id && <details><summary>Источник</summary>
      {task.source_url && /^https?:\/\//i.test(task.source_url)
        ? <p><a href={task.source_url} target="_blank" rel="noreferrer">{task.source_url}</a></p>
        : <p>{task.source_text}</p>}
    </details>}
    {editing && <TaskEditor task={task} onCancel={() => setEditing(false)} onSaved={(saved) => {
      setEditing(false);
      onSaved(saved);
    }} />}
    {change && !editing && <div className={styles.actions}>
      <IconAction icon="edit" label="Изменить задачу" disabled={disabled} onClick={() => { setScheduling(false); setEditing(true); }} />
      <IconAction icon={task.status === "open" ? "complete" : "reopen"} label={task.status === "open" ? "Завершить" : "Вернуть в работу"}
        disabled={disabled} onClick={() => change({
        status: task.status === "open" ? "completed" : "open", due_date: task.due_date ?? null,
      })} />
      <IconAction icon="date" label="Перенести" disabled={disabled} aria-expanded={scheduling} onClick={() => setScheduling(!scheduling)} />
      {task.status === "open" && <IconAction icon="bell" label="Напоминание о задаче" disabled={disabled}
        aria-expanded={reminderOpen} onClick={() => setReminderOpen(!reminderOpen)} />}
    </div>}
    {scheduling && <form onSubmit={schedule} className={styles.actions}>
      <label>Срок <input type="date" disabled={disabled} value={date} onChange={(event) => setDate(event.target.value)} /></label>
      <button disabled={disabled}>Сохранить срок</button>
    </form>}
    {reminderOpen && change && !editing && task.status === "open" &&
      <ReminderEditor kind="task" url={`/api/v1/workspaces/${encodeURIComponent(task.workspace_id)}/tasks/${encodeURIComponent(task.id)}/reminder`} />}
  </div>;
}

export function TaskList({ workspaceId, canEdit, openOnly = false, view, calendar, calendarEvents, calendarFeedback, detailsWidth, onResize }: {
  workspaceId: string; canEdit: boolean; openOnly?: boolean;
  detailsWidth: number; onResize: (width: number, commit: boolean) => void;
} & ({ view: "calendar"; calendar: CalendarSelection; calendarEvents: CalendarEventGrid; calendarFeedback: ReactNode } | {
  view: "today" | "all" | "upcoming"; calendar?: never; calendarEvents?: never; calendarFeedback?: never;
})) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [after, setAfter] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [day] = useState(localDay);
  const [priority, setPriority] = useState<Priority | "">("");
  const [tagInput, setTagInput] = useState("");
  const [tag, setTag] = useState("");
  const [sort, setSort] = useState<Sort>("newest");
  const [archived, setArchived] = useState(false);
  const [selection, setSelection] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [detailId, setDetailId] = useState<string | null>(null);
  const detailTrigger = useRef<HTMLButtonElement | null>(null);
  const taskList = useRef<HTMLDivElement | null>(null);
  const focusMobileDetails = useCallback((pane: HTMLElement | null) => {
    if (pane && matchMedia("(max-width: 1000px)").matches) pane.focus();
  }, []);
  const detail = tasks.find((task) => task.id === detailId);
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/tasks`;
  const params = new URLSearchParams(calendar ? { start: calendar.start, end: calendar.end } :
    view === "all" ? { sort: sort ?? "newest", archived: String(archived) } : { day });
  if (view === "today") params.set("include_completed", String(!openOnly));
  if (priority) params.set("priority", priority);
  if (tag) params.set("tag", tag);
  const listUrl = `${url}${view === "all" ? "" : `/${view}`}?${params}`;

  function closeDetails() {
    // Rescheduling may move the original trigger to another day or out of this period.
    const focusTarget = detailTrigger.current?.isConnected ? detailTrigger.current : taskList.current;
    focusTarget?.focus();
    detailTrigger.current = null;
    setDetailError("");
    setDetailId(null);
  }

  function openDetails(task: Task, trigger: HTMLButtonElement) {
    if (task.id === detailId && detailTrigger.current === trigger) {
      closeDetails();
      return;
    }
    detailTrigger.current = trigger;
    setDetailError("");
    setDetailId(task.id);
  }

  function reload() {
    setError("");
    setDetailError("");
    setLoading(true);
    setSelection([]);
    setRefresh((value) => value + 1);
  }

  function applyUpdate(updated: Task) {
    if (view !== "today") {
      reload();
      if (view === "upcoming" || view === "calendar") setMessage("Задача обновлена.");
      return;
    }
    const belongsToToday = (!updated.due_date && !updated.start_date) ||
      Boolean(updated.due_date && updated.due_date <= day) ||
      Boolean(updated.start_date && updated.start_date <= day);
    const visible = belongsToToday && (!openOnly || updated.status === "open") &&
      (!priority || updated.priority === priority) && (!tag || updated.tags.includes(tag));
    setTasks((list) => list.flatMap((item) => item.id === updated.id ? visible ? [updated] : [] : [item]));
  }

  useEffect(() => {
    const request = new AbortController();
    void json<TaskPage>(listUrl, { signal: request.signal }).then((page) => {
      if (request.signal.aborted) return;
      setTasks(page.items);
      setAfter(page.next_cursor ?? null);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [listUrl, refresh]);

  async function more() {
    if (!after || busy) return;
    setBusy(true);
    setError("");
    try {
      const page = await json<TaskPage>(`${listUrl}&after=${encodeURIComponent(after)}`);
      setTasks((list) => [...list, ...page.items]);
      setAfter(page.next_cursor ?? null);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function change(task: Task, values: TaskChange) {
    if (busy) return;
    setBusy(true);
    setError("");
    setDetailError("");
    setMessage("");
    try {
      const updated = await write<Task>(`${url}/${task.id}`, values, "PATCH", { "If-Match": `"${task.version}"` });
      applyUpdate(updated);
    } catch (failure) {
      const reportError = task.id === detailId ? setDetailError : setError;
      reportError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function bulk(action: TaskAction) {
    if (busy || loading || selection.length === 0) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const items = tasks.filter((task) => selection.includes(task.id))
        .map(({ id, version }) => ({ id, version }));
      const result = await write<TaskBatchResult>(`${url}/bulk`, { action, items }, "POST");
      setMessage(`Обновлено задач: ${result.changed}.`);
      reload();
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  function renderRows(items: Task[]) {
    return <ul className={`${styles.items} ${styles.taskRows}`}>{items.map((task) => <li key={task.id}
      data-selected={task.id === detailId}>
      {canEdit && !archived && view === "today" && <IconAction
        icon={task.status === "open" ? "complete" : "reopen"}
        label={task.status === "open" ? "Завершить" : "Вернуть в работу"}
        disabled={busy || loading} onClick={() => change(task, {
          status: task.status === "open" ? "completed" : "open", due_date: task.due_date ?? null,
        })} />}
      {canEdit && view === "all" && <input type="checkbox" aria-label={`Выбрать ${task.title}`}
        checked={selection.includes(task.id)} disabled={busy || loading || (!selection.includes(task.id) && selection.length >= 50)}
        onChange={(event) => {
          const checked = event.target.checked;
          setSelection((ids) => checked ? [...ids, task.id] : ids.filter((id) => id !== task.id));
        }} />}
      <button type="button" className={styles.taskTitle} aria-expanded={task.id === detailId}
        aria-controls={task.id === detailId ? "task-inspector" : undefined}
        onClick={(event) => openDetails(task, event.currentTarget)}>{task.title}</button>
      <span className={styles.taskMeta}>{task.status === "completed" ? "Выполнена" : task.due_date}</span>
    </li>)}</ul>;
  }

  const upcomingGroups = new Map<string, Task[]>();
  if (view === "upcoming") {
    // The API orders pages by this date, so extending the list also extends its groups.
    for (const task of tasks) {
      const date = upcomingDate(task, day);
      if (!date) continue;
      const group = upcomingGroups.get(date);
      if (group) group.push(task);
      else upcomingGroups.set(date, [task]);
    }
  }

  return <div className={styles.taskLayout} data-details={Boolean(detail)}
    style={{ "--details-width": `${detailsWidth}px` } as CSSProperties}>
    <div ref={taskList} className={styles.taskList} role="region" aria-label="Список задач" tabIndex={0}>
    {view === "all" && <div className={styles.actions}>
      <button type="button" aria-pressed={archived} disabled={busy || loading} onClick={() => {
        setArchived(!archived);
        setSelection([]);
        setError("");
        setMessage("");
        setLoading(true);
      }}>Архив</button>
      <label>Сортировка <select value={sort} disabled={busy || loading} onChange={(event) => {
        const value = event.target.value;
        if (value !== "newest" && value !== "due" && value !== "title") return;
        setSort(value);
        setSelection([]);
        setError("");
        setLoading(true);
      }}>
        <option value="newest">Сначала новые</option><option value="due">По сроку</option><option value="title">По названию</option>
      </select></label>
    </div>}
    {(view === "today" || view === "all") && <form className={styles.actions} onSubmit={(event) => {
      event.preventDefault();
      const filter = tagInput.trim().toLowerCase();
      if (filter === tag) return;
      setError("");
      setSelection([]);
      setLoading(true);
      setTag(filter);
    }}>
      <label>Приоритет задач <select value={priority} disabled={busy || loading} onChange={(event) => {
        const value = event.target.value;
        if (value !== "" && value !== "low" && value !== "normal" && value !== "high") return;
        setError("");
        setSelection([]);
        setLoading(true);
        setPriority(value);
      }}>
        <option value="">Любой</option>
        {Object.entries(priorities).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select></label>
      <label>Фильтр по тегу <input value={tagInput} maxLength={32} onChange={(event) => setTagInput(event.target.value)} /></label>
      <button disabled={busy || loading}>Применить тег</button>
    </form>}
    {loading && <p role="status">Загружаем задачи…</p>}
    {error && <>
      <p role="alert">{error}</p>
      <button type="button" disabled={busy || loading} onClick={reload}>Обновить список</button>
    </>}
    {message && <p role="status">{message}</p>}
    {selection.length > 0 && <div className={styles.actions} role="group" aria-label="Действия с выбранными задачами">
      <span>Выбрано: {selection.length}</span>
      {archived
        ? <IconAction icon="restore" label="Восстановить выбранные" disabled={busy || loading} onClick={() => bulk("restore")} />
        : <>
          <IconAction icon="complete" label="Завершить выбранные" disabled={busy || loading} onClick={() => bulk("complete")} />
          <IconAction icon="reopen" label="Вернуть выбранные в работу" disabled={busy || loading} onClick={() => bulk("reopen")} />
          <IconAction icon="archive" label="Архивировать выбранные" disabled={busy || loading} onClick={() => bulk("archive")} />
        </>}
    </div>}
    {calendarFeedback}
    {!loading && !error && tasks.length === 0 && (view !== "calendar" || calendarEvents?.empty) && <p>{view === "today" ? "На сегодня пока нет задач." :
      view === "upcoming" ? "Нет задач с будущей датой начала или сроком." :
      view === "calendar" ? "В этом периоде нет задач и событий." :
      archived ? "В архиве пока нет задач." : "Задачи не найдены."}</p>}
    {view === "all" && renderRows(tasks)}
    {calendar && calendarEvents && <CalendarGrid calendar={calendar} tasks={tasks} detailId={detailId} events={calendarEvents}
      canMove={canEdit && !busy && !loading} onOpen={openDetails}
      onMove={(task, day) => void change(task, { status: task.status, due_date: day })} />}
    {view === "upcoming" && Array.from(upcomingGroups, ([date, items]) => <section key={date}>
      <h2><time dateTime={date}>{upcomingHeading.format(new Date(date))}</time></h2>
      {renderRows(items)}
    </section>)}
    {view === "today" && groups.map((group) => {
      const items = tasks.filter((task) => groupTask(task, day) === group);
      return items.length > 0 && <section key={group}>
        <h2>{group}</h2>
        {renderRows(items)}
      </section>;
    })}
    {after && <button type="button" disabled={busy || loading} onClick={more}>Показать ещё</button>}
    </div>
    {detail && <>
      <PaneDivider className={styles.detailDivider} label="Ширина панели задачи" width={detailsWidth}
        minimum={270} maximum={500} direction={-1} onResize={onResize} />
      <aside id="task-inspector" tabIndex={-1} ref={focusMobileDetails} className={styles.inspector}
        data-error={Boolean(detailError)}
        aria-label="Детали задачи" onKeyDown={(event) => {
        if (event.key === "Escape") closeDetails();
      }}>
        <div className={styles.inspectorTop}>
          <span>Задача</span>
          <IconAction icon="close" label="Закрыть детали задачи" onClick={closeDetails} />
        </div>
        {detailError && <div>
          <p role="alert">{detailError}</p>
          <button type="button" disabled={busy || loading} onClick={reload}>Обновить список</button>
        </div>}
        <TaskDetails key={`${detail.id}:${detail.version}`} task={detail} disabled={busy || loading}
          change={canEdit && !archived && selection.length === 0 ? (values) => change(detail, values) : null}
          onSaved={applyUpdate} />
      </aside>
    </>}
  </div>;
}
