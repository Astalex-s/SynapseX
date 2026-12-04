"use client";

import type { components } from "@synapsex/api-client";
import { useEffect, useState, type FormEvent } from "react";
import { workspaceErrorMessage, json, write } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { priorities, TaskEditor } from "./task-editor";

type Task = components["schemas"]["Task"];
type TaskPage = components["schemas"]["TaskPage"];
type TaskChange = components["schemas"]["TaskChange"];
type TaskBatch = components["schemas"]["TaskBatch"];
type TaskBatchResult = components["schemas"]["TaskBatchResult"];
type TaskAction = TaskBatch["action"];
type Sort = NonNullable<import("@synapsex/api-client").operations["list_tasks"]["parameters"]["query"]>["sort"];
type Priority = Task["priority"];
const groups = ["Просрочено", "На сегодня", "Без срока"] as const;

function localDay() {
  const parts = new Intl.DateTimeFormat("en", { year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date());
  return ["year", "month", "day"].map((kind) => parts.find((part) => part.type === kind)?.value).join("-");
}

function groupTask(task: Task, day: string) {
  if (task.due_date && task.due_date < day) return groups[0];
  if (task.start_date || task.due_date) return groups[1];
  return groups[2];
}

function TaskRow({ task, change, disabled, onSaved, selected, onSelect }: {
  task: Task; change: ((changes: TaskChange) => void) | null; disabled: boolean; onSaved: (task: Task) => void;
  selected: boolean; onSelect?: (selected: boolean) => void;
}) {
  const [date, setDate] = useState(task.due_date ?? "");
  const [scheduling, setScheduling] = useState(false);
  const [editing, setEditing] = useState(false);

  function schedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    change?.({ status: task.status, due_date: date || null });
  }

  return <li>
    {onSelect && <label>
      <input type="checkbox" checked={selected} disabled={disabled}
        onChange={(event) => onSelect(event.target.checked)} /> Выбрать {task.title}
    </label>}
    <p>{task.title} {task.status === "completed" && <span>· Выполнена</span>}</p>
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
      <button type="button" disabled={disabled} onClick={() => { setScheduling(false); setEditing(true); }}>Изменить задачу</button>
      <button type="button" disabled={disabled} onClick={() => change({
        status: task.status === "open" ? "completed" : "open", due_date: task.due_date ?? null,
      })}>{task.status === "open" ? "Завершить" : "Вернуть в работу"}</button>
      <button type="button" disabled={disabled} aria-expanded={scheduling} onClick={() => setScheduling(!scheduling)}>Перенести</button>
    </div>}
    {scheduling && <form onSubmit={schedule} className={styles.actions}>
      <label>Срок <input type="date" disabled={disabled} value={date} onChange={(event) => setDate(event.target.value)} /></label>
      <button disabled={disabled}>Сохранить срок</button>
    </form>}
  </li>;
}

export function TaskList({ workspaceId, canEdit, openOnly = false, view }: {
  workspaceId: string; canEdit: boolean; openOnly?: boolean; view: "today" | "all";
}) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [after, setAfter] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [day] = useState(localDay);
  const [priority, setPriority] = useState<Priority | "">("");
  const [tagInput, setTagInput] = useState("");
  const [tag, setTag] = useState("");
  const [sort, setSort] = useState<Sort>("newest");
  const [archived, setArchived] = useState(false);
  const [selection, setSelection] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/tasks`;
  const params = new URLSearchParams(view === "today"
    ? { day, include_completed: String(!openOnly) }
    : { sort: sort ?? "newest", archived: String(archived) });
  if (priority) params.set("priority", priority);
  if (tag) params.set("tag", tag);
  const listUrl = `${url}${view === "today" ? "/today" : ""}?${params}`;

  function reload() {
    setError("");
    setLoading(true);
    setSelection([]);
    setRefresh((value) => value + 1);
  }

  function applyUpdate(updated: Task) {
    if (view === "all") {
      reload();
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
    try {
      const updated = await write<Task>(`${url}/${task.id}`, values, "PATCH", { "If-Match": `"${task.version}"` });
      applyUpdate(updated);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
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
    return <ul className={styles.items}>{items.map((task) => <TaskRow key={`${task.id}:${task.version}`}
      task={task} disabled={busy || loading || (!selection.includes(task.id) && selection.length >= 50)}
      change={canEdit && !archived && selection.length === 0 ? (values) => change(task, values) : null}
      onSaved={applyUpdate} selected={selection.includes(task.id)} onSelect={canEdit && view === "all"
        ? (selected) => setSelection((ids) => selected ? [...ids, task.id] : ids.filter((id) => id !== task.id))
        : undefined} />)}</ul>;
  }

  return <>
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
    <form className={styles.actions} onSubmit={(event) => {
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
    </form>
    {loading && <p role="status">Загружаем задачи…</p>}
    {error && <>
      <p role="alert">{error}</p>
      <button type="button" disabled={busy || loading} onClick={reload}>Обновить список</button>
    </>}
    {message && <p role="status">{message}</p>}
    {selection.length > 0 && <div className={styles.actions} role="group" aria-label="Действия с выбранными задачами">
      <span>Выбрано: {selection.length}</span>
      {archived
        ? <button type="button" disabled={busy || loading} onClick={() => bulk("restore")}>Восстановить выбранные</button>
        : <>
          <button type="button" disabled={busy || loading} onClick={() => bulk("complete")}>Завершить выбранные</button>
          <button type="button" disabled={busy || loading} onClick={() => bulk("reopen")}>Вернуть выбранные в работу</button>
          <button type="button" disabled={busy || loading} onClick={() => bulk("archive")}>Архивировать выбранные</button>
        </>}
    </div>}
    {!loading && !error && tasks.length === 0 && <p>{view === "today" ? "На сегодня пока нет задач." :
      archived ? "В архиве пока нет задач." : "Задачи не найдены."}</p>}
    {view === "all" ? renderRows(tasks) : groups.map((group) => {
      const items = tasks.filter((task) => groupTask(task, day) === group);
      return items.length > 0 && <section key={group}>
        <h2>{group}</h2>
        {renderRows(items)}
      </section>;
    })}
    {after && <button type="button" disabled={busy || loading} onClick={more}>Показать ещё</button>}
  </>;
}
